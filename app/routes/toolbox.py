"""
工具箱接口
提供各种测试工具的后端支持
"""
import os
import json
from flask import request, jsonify, current_app, g
from app.utils.permission import login_required
from flask.views import MethodView
from flask_smorest import Blueprint
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash
from app.tools.toolbox.test_case_generator import (
    TestCaseGenerator,
    FieldConstraint,
    FieldType
)
from app.tools.tool_excel_db.excel_db_comparator import ExcelDBComparator
from app.schemas.common import MessageResponseSchema

toolbox_blp = Blueprint(
    'toolbox', __name__,
    url_prefix='/api/toolbox',
    description="工具箱"
)

# 向后兼容
toolbox_bp = toolbox_blp

def convert_field_type(type_str):
    """将字符串转换为 FieldType 枚举"""
    type_mapping = {
        'string': FieldType.STRING,
        'integer': FieldType.INTEGER,
        'float': FieldType.FLOAT,
        'boolean': FieldType.BOOLEAN,
        'array': FieldType.ARRAY,
        'object': FieldType.OBJECT,
        'email': FieldType.EMAIL,
        'phone': FieldType.PHONE,
        'date': FieldType.DATE,
    }
    return type_mapping.get(type_str, FieldType.STRING)


@toolbox_blp.route('/generate-test-cases')
class GenerateTestCasesView(MethodView):
    """生成测试用例"""

    @toolbox_blp.response(200, MessageResponseSchema)
    @toolbox_blp.alt_response(400, schema=MessageResponseSchema, description="参数错误")
    @toolbox_blp.alt_response(500, schema=MessageResponseSchema, description="生成失败")
    @login_required
    def post(self):
        """生成测试用例。"""
        try:
            data = request.get_json()

            if not data.get('tool_name'):
                return jsonify({'error': '工具名称不能为空'}), 400

            if not data.get('base_params'):
                return jsonify({'error': '基准参数不能为空'}), 400

            if not data.get('constraints'):
                return jsonify({'error': '字段约束不能为空'}), 400

            base_params = data.get('base_params')
            if isinstance(base_params, str):
                base_params = json.loads(base_params)

            constraints_data = data.get('constraints')
            if isinstance(constraints_data, str):
                constraints_data = json.loads(constraints_data)

            constraints = []
            for cd in constraints_data:
                field_type = convert_field_type(
                    cd.get('field_type', 'string')
                )

                constraint = FieldConstraint(
                    field_name=cd.get('field_name'),
                    field_type=field_type,
                    required=cd.get('required', True),
                    min_length=cd.get('min_length'),
                    max_length=cd.get('max_length'),
                    min_value=cd.get('min_value'),
                    max_value=cd.get('max_value'),
                    pattern=cd.get('pattern'),
                    enum_values=cd.get('enum_values'),
                    unique=cd.get('unique', False),
                    description=cd.get('description', '')
                )
                constraints.append(constraint)

            generator = TestCaseGenerator(base_params, constraints)

            test_cases = generator.generate_all_cases(
                include_positive=data.get('include_positive', True),
                include_negative=data.get('include_negative', True),
                include_boundary=data.get('include_boundary', True),
                include_combination=data.get(
                    'include_combination', True
                ),
                combination_depth=2
            )

            test_data_folder = os.path.join(
                os.path.dirname(os.path.dirname(__file__)),
                'test_data'
            )

            saved_files = generator.save_to_folder(
                folder_path=test_data_folder,
                file_prefix=data.get('tool_name', 'test_case'),
                formats=['json', 'markdown']
            )

            stats = generator.get_statistics()

            return jsonify({
                'success': True,
                'message': '用例生成成功',
                'stats': stats,
                'files': [
                    os.path.basename(
                        saved_files.get('json', '')
                    ),
                    os.path.basename(
                        saved_files.get('markdown', '')
                    )
                ]
            }), 200

        except json.JSONDecodeError as e:
            return jsonify({
                'error': f'JSON 格式错误: {str(e)}'
            }), 400
        except ValueError as e:
            return jsonify({
                'error': f'参数错误: {str(e)}'
            }), 400
        except Exception as e:
            return jsonify({
                'error': f'生成失败: {str(e)}'
            }), 500


@toolbox_blp.route('/compare-excel-db')
class CompareExcelDbView(MethodView):
    """Excel与数据库数据比对"""

    @toolbox_blp.response(200, MessageResponseSchema)
    @toolbox_blp.alt_response(400, schema=MessageResponseSchema, description="参数错误")
    @toolbox_blp.alt_response(500, schema=MessageResponseSchema, description="比对失败")
    @login_required
    def post(self):
        """Accept shared file IDs; legacy multipart uploads use the same service."""
        from app.services import file_service
        from app.models.base import db
        try:
            request.max_content_length = int(current_app.config.get('FILE_MAX_UPLOAD_BYTES', 50 * 1024 * 1024)) + 1024 * 1024
            if request.is_json:
                data = request.get_json(silent=True)
                if not isinstance(data, dict) or set(data) - {'fileId', 'sql', 'mappings', 'sheet_name'}:
                    raise ValueError('比对仅接受 fileId、sql、mappings 和 sheet_name')
                file_id = data.get('fileId')
                if not isinstance(file_id, str) or not file_id:
                    raise ValueError('请先上传 Excel 并提供 fileId')
                mappings = data.get('mappings')
            else:
                if set(request.files) != {'file'} or len(request.files.getlist('file')) != 1 or set(request.form) - {'sql', 'mappings', 'sheet_name'}:
                    raise ValueError('请上传单个 Excel 文件，并提供 sql 和 mappings')
                data = request.form
                try:
                    mappings = json.loads(data.get('mappings', ''))
                except (json.JSONDecodeError, TypeError) as exc:
                    raise ValueError('映射关系必须是有效的 JSON 数组') from exc
                file_id = None
            sql = data.get('sql')
            if not isinstance(sql, str) or not sql.strip():
                raise ValueError('SQL 语句不能为空')
            if len(sql) > 50000:
                raise ValueError('SQL 语句过长')
            sheet_name = data.get('sheet_name')
            if sheet_name is not None and (not isinstance(sheet_name, str) or len(sheet_name) > 255):
                raise ValueError('工作表名称无效')
            if not isinstance(mappings, list) or not 1 <= len(mappings) <= 200:
                raise ValueError('请提供 1 至 200 项字段映射')
            for mapping in mappings:
                if not isinstance(mapping, dict) or set(mapping) - {'excel_column', 'db_column', 'is_key', 'compare'}:
                    raise ValueError('字段映射格式无效')
                if any(not isinstance(mapping.get(key), str) or not 1 <= len(mapping[key]) <= 255 for key in ('excel_column', 'db_column')):
                    raise ValueError('Excel 列名和数据库列名不能为空')
                if any(key in mapping and not isinstance(mapping[key], bool) for key in ('is_key', 'compare')):
                    raise ValueError('映射中的 is_key 和 compare 必须为布尔值')
            if file_id is None:
                file_id = file_service.upload_file(g.current_user, request.files['file'], purpose='excel_compare').id
            stored = file_service.get_file(g.current_user, file_id, purpose='excel_compare', project_id=None)
            with file_service.verified_file_path(stored) as file_path:
                comparator = ExcelDBComparator(current_app.config['SQLALCHEMY_DATABASE_URI'])
                try:
                    report = comparator.run_compare(excel_path=str(file_path), sql=sql,
                        mapping_config=mappings, sheet_name=sheet_name or None).to_dict()
                finally:
                    comparator.engine.dispose()
            # Preserve the previous response keys for old integrations.
            return jsonify({'code': 0, 'data': {'report': report, 'fileId': stored.id},
                            'success': True, 'report': report}), 200
        except file_service.FileServiceError as exc:
            db.session.rollback()
            return jsonify({'code': exc.status_code, 'message': str(exc), 'error': str(exc),
                            'reasonCode': exc.reason_code}), exc.status_code
        except ValueError as exc:
            return jsonify({'code': 400, 'message': str(exc), 'error': str(exc)}), 400
        except ImportError:
            return jsonify({'code': 503, 'reasonCode': 'EXCEL_READER_UNAVAILABLE',
                            'message': 'Excel 读取组件未就绪，请安装 requirements.txt 中的 openpyxl 和 xlrd'}), 503
        except HTTPException:
            raise
        except Exception:
            db.session.rollback()
            current_app.logger.exception('Excel comparison failed')
            return jsonify({'code': 500, 'message': '比对失败，请检查文件、映射与查询配置',
                            'error': '比对失败，请检查文件、映射与查询配置'}), 500


@toolbox_blp.route('/crack-hash')
class CrackHashView(MethodView):
    """哈希转明文 - 通过常见密码字典匹配"""

    # 内置常见密码字典
    COMMON_PASSWORDS = [
        # 纯数字
        '0', '1', '123', '1234', '12345', '123456', '1234567',
        '12345678', '123456789', '1234567890', '111111', '666666',
        '888888', '000000', '654321', '987654321',
        # 简单密码
        'password', 'password1', 'password123', 'admin', 'admin123',
        'admin888', 'root', 'root123', 'test', 'test123', 'test1234',
        'qwerty', 'qwerty123', 'abc123', 'abc1234', 'abcd1234',
        'iloveyou', 'welcome', 'monkey', 'dragon', 'master',
        'letmein', 'login', 'princess', 'sunshine', 'trustno1',
        # 常见中文拼音
        'woaini', 'woaini123', 'woaini1314', 'aini1314',
        # 带特殊字符
        'P@ssw0rd', 'P@ssword1', 'Admin@123', 'Test@123',
        'Qwer@1234', 'Pass@123', 'Pass@1234', 'Abc@1234',
        'Admin@1234', 'Root@123',
        # 键盘序列
        'qwer1234', 'asdf1234', 'zxcv1234', 'qazwsx',
        'q1w2e3r4', '1q2w3e4r', '1qaz2wsx',
    ]

    @toolbox_blp.response(200, MessageResponseSchema)
    @login_required
    def post(self):
        """尝试通过字典匹配破解哈希值对应的明文密码。"""
        try:
            data = request.get_json()
            hash_value = data.get('hash', '').strip()
            extra_passwords = data.get('extra_passwords', [])

            if not hash_value:
                return jsonify({'error': '哈希值不能为空'}), 400

            # 合并内置字典和用户自定义密码
            passwords_to_try = list(self.COMMON_PASSWORDS)
            if extra_passwords:
                passwords_to_try.extend(extra_passwords)

            # 逐个尝试匹配
            for pwd in passwords_to_try:
                if check_password_hash(hash_value, pwd):
                    return jsonify({
                        'success': True,
                        'found': True,
                        'password': pwd,
                        'message': f'匹配成功，明文密码为: {pwd}'
                    }), 200

            return jsonify({
                'success': True,
                'found': False,
                'password': None,
                'message': '未在字典中找到匹配的明文密码，可尝试添加自定义密码列表'
            }), 200

        except Exception as e:
            return jsonify({'error': f'破解失败: {str(e)}'}), 500
