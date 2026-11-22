export const knowledgeRoles = {
  ADMIN: { label: '系统管理员', examples: ['账号与权限说明', '系统维护规范', '运维操作手册'] },
  PMC: { label: 'PMC计划员', examples: ['排产规则', '齐套检查规程', '领料协同流程'] },
  WAREHOUSE: { label: '仓管员', examples: ['收货上架流程', '扫码拣货指引', '出库复核规程'] },
  QUALITY: { label: '质检员', examples: ['检验标准', '抽检作业说明', '质量异常处理规范'] },
  INVENTORY: { label: '库存管理员', examples: ['盘点规程', '安全库存规则', '盘点差异处理规范'] },
  WORKER: { label: '生产工人', examples: ['备料区领料指引', '现场作业说明', '缺料反馈流程'] }
}

export const knowledgeLibraryLabels = {
  system: '公共资料', role: '岗位资料', personal: '个人资料', all: '全部授权资料'
}
