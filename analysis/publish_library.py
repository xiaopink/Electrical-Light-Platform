import os, json, shutil
d='/Users/visionwang/iCloud云盘（归档）/Documents/工作管理/投标/电网/测试/平台开发/模块库_demo'
drop_prefix=['（一）','（二）','技术偏差表.docx']
keep=[]
for n in os.listdir(d):
    if any(n.startswith(p) for p in ['（一）','（二）']) or n=='技术偏差表.docx':
        os.remove(os.path.join(d,n))
    elif n.endswith('.docx'):
        keep.append(n)
man=json.load(open(d+'/manifest.json',encoding='utf-8'))
man=[r for r in man if not r['模块名称'].startswith('（一）') and not r['模块名称'].startswith('（二）') and r['模块名称']!='技术偏差表']
types={
 '业绩文件':'附录扫描件类-业绩',
 '招标文件第三章评标办法前附表之四“技术评分标准”涉及的支撑材料':'附录扫描件类-支撑材料',
 '招标文件规定的其他应提交的技术文件':'附录扫描件类-其他',
 '检测检验报告':'附录扫描件类-检测报告',
 '认证证书':'附录扫描件类-资质证书',
 '主要技术人员、项目经理及其相关证书':'附录扫描件类-人员资质',
 '售后服务保障及承诺':'文本方案类',
 '质量保证措施方案':'文本方案类',
 '技术服务，包括培训、安装指导等':'文本方案类',
 '生产场地、生产能力及剩余产能列表、厂房面积':'文本方案类',
 '生产装备':'附录扫描件类-生产',
 '调试试验场所、试验检测设备':'附录扫描件类-生产',
 '制造工艺':'文本方案类',
 '符合招标文件投标人资格要求的证明文件':'文本方案类',
 '技术特性参数表':'文本方案类',
 '货物组件材料配置表':'表格类',
 '资质业绩凭证单（如有），按分标提供':'待确认类',
 '投标主体承诺函':'待确认类',
 '制造商授权委托书（如有）':'待确认类',
 '其他':'待确认类',
}
for r in man:
    r['分类']=types.get(r['模块名称'],r['模块名称'][:8])
    r['大小KB']=round(os.path.getsize(d+'/'+r['文件'])/1024,1)
json.dump(man,open(d+'/manifest.json','w',encoding='utf-8'),ensure_ascii=False,indent=2)
print('保留模块数:',len(man))
import shutil as _s
tot=sum(os.path.getsize(d+'/'+r['文件']) for r in man)
print('模块库总大小: %.1f MB'%(tot/1024/1024))
