/** 将后端 size_kb 转为展示文本：小于 1 MB 用 KB，其余用 MB。 */
export function formatFileSize(sizeKb) {
  if (sizeKb == null) return '—'
  const value = Number(sizeKb)
  if (!Number.isFinite(value) || value < 0) return '—'
  if (value < 1024) {
    const kb = Number(value.toFixed(1))
    return `${Number.isInteger(kb) ? kb : kb.toFixed(1)} KB`
  }
  return `${(value / 1024).toFixed(1)} MB`
}
