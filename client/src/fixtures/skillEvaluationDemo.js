// 来自 skill-validation-preview 复用包，仅用于页面演示，未连接测试后端。
export const skillEvaluationDemo = {
  skillName: 'teslax-case-authoring',
  version: 'v1.1.4',
  stages: [
    {
      id: 'structure',
      name: '结构检查',
      icon: 'scan-line',
      status: 'complete',
      meta: '已完成 · 12 秒',
      goal: '检查 Skill 的结构、说明与资源引用是否完整，为后续执行建立可用基础。',
      exit: '结构与引用检查完成，阻断项为 0。',
      summary: '7 / 7 项检查完成',
      annotation: '结构检查只证明结构合规。',
      metrics: { completed: 7, total: 7, passed: 7, issues: 0, unit: '项检查' },
      checks: [
        ['名称与描述', '命名合法，描述清楚说明适用场景与边界。', '2 / 2', 'complete'],
        ['格式与元数据', 'Frontmatter 格式有效，调用配置与说明一致。', '2 / 2', 'complete'],
        ['资源引用与完整性', '脚本、参考资料可找到，无未完成占位内容。', '3 / 3', 'complete']
      ],
      logs: [
        ['14:20:01', '开始结构检查', '读取 Skill 说明及资源引用。'],
        ['14:20:06', '格式与命名检查通过', '未发现缺失字段或无效元数据。'],
        ['14:20:13', '结构检查完成', '7 项检查通过，0 项阻断。']
      ],
      artifacts: [
        ['structure-check.json', '7 项结构检查结果 · 示例产物', '已生成'],
        ['resource-map.json', '脚本与参考文件的引用关系 · 示例产物', '已生成']
      ]
    },
    {
      id: 'scripts',
      name: '脚本测试',
      icon: 'terminal',
      status: 'complete',
      meta: '已完成 · 38 秒',
      goal: '验证附带脚本在正常、异常输入及依赖缺失场景下的可观察行为与关键约束。',
      exit: '关键脚本场景通过，异常行为符合预期。',
      summary: '26 / 26 个场景完成',
      annotation: '脚本测试结论仅覆盖已测试的脚本行为。',
      metrics: { completed: 26, total: 26, passed: 26, issues: 0, unit: '个场景' },
      checks: [
        ['正常输入', '检查用例生成、字段处理与结果输出。', '12 / 12', 'complete'],
        ['异常输入与依赖缺失', '检查无效参数、缺失材料及依赖不可用时的处理。', '8 / 8', 'complete'],
        ['关键约束', '检查断言来源、输出脱敏与保存门禁。', '6 / 6', 'complete']
      ],
      logs: [
        ['14:20:14', '开始脚本测试', '使用隔离的示例材料运行脚本测试。'],
        ['14:20:32', '正常与异常场景完成', '20 个场景通过。'],
        ['14:20:52', '关键约束验证完成', '26 个场景通过，0 项失败。']
      ],
      artifacts: [
        ['script-test-results.json', '26 个脚本测试结果 · 示例产物', '已生成'],
        ['script-output.log', '脚本实际输出与异常处理记录 · 示例产物', '已生成']
      ]
    },
    {
      id: 'triggers',
      name: '触发测试',
      icon: 'mouse-pointer-2',
      status: 'active',
      meta: '进行中 · 9 / 12',
      goal: '确认明确调用与自然语言请求能够正确选用 Skill，同时避免无关请求被误选。',
      exit: '该触发与不该触发的场景均符合预期。',
      summary: '9 / 12 个场景已执行',
      annotation: '8 通过 · 1 项问题 · 3 待执行',
      metrics: { completed: 9, total: 12, passed: 8, issues: 1, unit: '个场景' },
      checks: [
        ['明确调用', '使用 $skill-name 指定 Skill，核对是否正确加载。', '4 / 4 通过', 'complete'],
        ['自然语言匹配', '任务表达不同，但目标一致时应正确选用。', '4 通过 · 1 问题', 'error'],
        ['无关请求', '仅解释材料或处理其他任务时，核对是否误触发。', '0 / 3 待执行', 'pending']
      ],
      issue: {
        title: '发现 1 项问题：自然语言请求未触发',
        request: '“帮我根据这段 curl 生成并保存 TeslaX 用例草稿。”',
        expected: '选用 teslax-case-authoring。',
        actual: '未选用该 Skill，需要继续定位原因。'
      },
      logs: [
        ['14:20:53', '开始触发测试', '计划验证 12 个请求场景。'],
        ['14:21:03', '明确调用检查完成', '4 个场景均正确加载 Skill。'],
        ['14:21:18', '发现自然语言请求未触发', '期望选用用例编写 Skill，实际未选用。', 'error'],
        ['14:21:19', '剩余场景待执行', '3 个无关请求场景尚未执行。']
      ],
      artifacts: [
        ['trigger-results.json', '已执行 9 个场景，剩余 3 个 · 示例产物', '生成中'],
        ['trigger-mismatch.md', '请求、预期与实际行为对照 · 示例产物', '已生成']
      ]
    },
    {
      id: 'tasks',
      name: '真实任务验证',
      icon: 'clipboard-check',
      status: 'pending',
      meta: '待开始',
      goal: '使用代表性用户请求与原始材料完成任务，核对执行过程及最终产物是否符合用户要求。',
      exit: '代表性任务完成，产物与用户要求一致。',
      summary: '计划验证 3 类任务',
      annotation: '待执行 · 尚无实际结果',
      metrics: null,
      checks: [
        ['代表性任务', '使用真实形态的契约、curl 与本地断言材料。', '待验证', 'pending'],
        ['过程与约束', '核对工具选择、执行边界及缺失信息的处理。', '待验证', 'pending'],
        ['最终产物', '检查内容正确、可用，并保留可追溯证据。', '待验证', 'pending']
      ],
      logs: [],
      artifacts: []
    },
    {
      id: 'regression',
      name: '修复与回归',
      icon: 'rotate-ccw',
      status: 'pending',
      meta: '待开始',
      goal: '复现已发现的问题，进行有依据的修复，并回归失败场景和受影响的原有场景。',
      exit: '已知问题闭环，受影响场景回归通过。',
      summary: '待确认回归范围',
      annotation: '前序验证完成后进入',
      metrics: null,
      checks: [
        ['复现与定位', '根据请求、执行记录和产物复现实际失败。', '待处理', 'pending'],
        ['修复与复测', '修复已证实的问题，核对原失败场景。', '待处理', 'pending'],
        ['相关场景回归', '复测受影响的原有场景，检查是否引入退化。', '待处理', 'pending']
      ],
      logs: [],
      artifacts: []
    }
  ]
}
