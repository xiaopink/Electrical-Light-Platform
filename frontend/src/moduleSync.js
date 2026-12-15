/** 同一模板章节的候选模块归为一组。 */
export const moduleGroupKey = item => item?.match_title || item?.name || ''

export function groupModules(items) {
  const groups = new Map()
  for (const item of Array.isArray(items) ? items : []) {
    if (!item?.name) continue
    const key = moduleGroupKey(item)
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(item)
  }
  return [...groups.entries()].map(([key, items]) => ({ key, items }))
}

/** 每个章节默认启用一个模块（多候选项时取排序第一项）。 */
export function defaultModuleNames(items) {
  return groupModules(items).map(group => group.items[0].name)
}

/**
 * 将填充页的勾选状态同步到最新模块库：
 * - 每个章节最多保留一个选中的候选模块；
 * - 原先所有章节均启用时，新章节自动启用其首项；
 * - 新增同章节候选不会覆盖用户已选版本；
 * - 已移除模块自动移出，同 ID 改名保留选择。
 */
export function synchronizeModuleSelection(previousItems, previousSelected, nextItems) {
  const previous = (Array.isArray(previousItems) ? previousItems : []).filter(item => item?.name)
  const next = (Array.isArray(nextItems) ? nextItems : []).filter(item => item?.name)
  const selected = new Set(Array.isArray(previousSelected) ? previousSelected : [])
  const previousGroups = groupModules(previous)
  const allGroupsEnabled = previousGroups.length === 0 || previousGroups.every(group =>
    group.items.some(item => selected.has(item.name))
  )
  const previousNameById = new Map(previous.map(item => [item.id, item.name]))

  const nextSelected = []
  for (const group of groupModules(next)) {
    const retained = group.items.find(item => {
      if (item.id != null && previousNameById.has(item.id)) return selected.has(previousNameById.get(item.id))
      return selected.has(item.name)
    })
    if (retained) {
      nextSelected.push(retained.name)
      continue
    }
    const previousGroup = previousGroups.find(old => old.key === group.key)
    const wasEnabled = previousGroup ? previousGroup.items.some(item => selected.has(item.name)) : false
    if (wasEnabled || (!previousGroup && allGroupsEnabled)) nextSelected.push(group.items[0].name)
  }
  return { items: next, selected: nextSelected }
}
