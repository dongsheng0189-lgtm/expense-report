// 純函式分頁切片（可測；操作紀錄每日 items 前端每頁 20 筆翻頁用）。
export const PAGE_SIZE = 20;

// 回 { items: 該頁項目, page: 夾在 [1,totalPages] 後的頁碼, totalPages, total }。
// 空清單視為 1 頁（0 筆）。頁碼超界自動夾回範圍。
export function paginate(items, page, perPage = PAGE_SIZE) {
  const all = items || [];
  const total = all.length;
  const totalPages = Math.max(1, Math.ceil(total / perPage));
  const p = Math.min(Math.max(1, Math.floor(page) || 1), totalPages);
  const start = (p - 1) * perPage;
  return { items: all.slice(start, start + perPage), page: p, totalPages, total };
}
