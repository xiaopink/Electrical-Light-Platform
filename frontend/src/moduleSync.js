/**
 * 将填充页的模块勾选状态同步到最新模块库列表。
 * - 首次加载默认全选；
 * - 原先全选时，新入库模块自动选中；
 * - 原先部分选择时，仅保留已有模块/同 ID 改名模块的选中状态；
 * - 已移除模块自动从勾选清单删除。
 */
export function synchronizeModuleSelection(previousItems, previousSelected, nextItems) {
  const previous = Array.isArray(previousItems) ? previousItems : []
  const next = (Array.isArray(nextItems) ? nextItems : []).filter(item => item?.name)
  const selected = new Set(Array.isArray(previousSelected) ? previousSelected : [])
  const allSelected = previous.length === 0 || previous.every(item => selected.has(item.name))
  const previousNameById = new Map(previous.map(item => [item.id, item.name]))

  const nextSelected = next
    .filter(item => {
      if (allSelected) return true
      if (item.id != null && previousNameById.has(item.id)) return selected.has(previousNameById.get(item.id))
      return selected.has(item.name)
    })
    .map(item => item.name)

  return { items: next, selected: nextSelected }
}
