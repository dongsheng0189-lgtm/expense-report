// /api/v1/fx 同時是開機端點（見 app/fx/routes.py）：除了匯率，還帶回 per-device 的
// boot 設定。所以三個 return 都要把 boot 一起帶出去，呼叫端只能打這一次。
export async function loadRates() {
  try {
    const res = await fetch('/api/v1/fx');
    const data = await res.json();
    if (data.status !== 'ok') {
      return { ok: false, base: data.base, currencies: data.currencies || [], boot: data.boot };
    }
    return {
      ok: true, base: data.base, currencies: data.currencies,
      rates: data.rates, fetchedAt: data.fetched_at, boot: data.boot,
    };
  } catch (err) {
    return { ok: false, base: 'USD', currencies: [], boot: null };
  }
}
