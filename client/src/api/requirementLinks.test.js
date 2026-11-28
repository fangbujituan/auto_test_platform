import {beforeEach,describe,expect,it,vi} from 'vitest'
import {getLinkedRequirements} from './requirementLinks'
const request=vi.hoisted(()=>vi.fn())
vi.mock('./request',()=>({default:request}))
beforeEach(()=>{request.mockReset();request.mockResolvedValue({data:{items:[]}})})
describe('typed reverse relation client',()=>{
 it('preserves the case namespace and explicit project and pagination',async()=>{
  await getLinkedRequirements('api',11,{project_id:3,page:2,per_page:20},{silentError:true})
  expect(request).toHaveBeenCalledWith({url:'/requirement-links/api/11',method:'get',params:{project_id:3,page:2,per_page:20},silentError:true})
 })
 it.each([['cases',11,3],['managed','../11',3],['api',0,3],['bugs',11,null]])('rejects invalid kind/id/project before a request: %s %s %s',async(kind,id,project)=>{
  await expect(getLinkedRequirements(kind,id,{project_id:project})).rejects.toThrow('关联对象地址无效');expect(request).not.toHaveBeenCalled()
 })
})
