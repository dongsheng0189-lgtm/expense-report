import { escapeHtml } from './admin_util.js';
import {
  lightLabel, parseAmountInput, categoryOptionsHtml,
} from './expenses_util.js';
import { formatDateTimeTW } from './audit_util.js';
import { Camera } from './camera.js';
import { openImageLightbox } from './lightbox.js';
import { mbToast } from './employee_app.js';
import { withBusy } from './ui_busy.js';
import {
  listPending, patchExpense, submitExpense, discardExpense, listCategories, noReceipt, reocrExpense,
} from './expenses_api.js';

// 確認區 pane（單欄卡片）：取代 showAppView 的表格版 showPendingView。
// 沿用全部後端 API 與 data-f/data-act 契約，只換外層結構。
export async function renderConfirmPane(container, { onCountChange } = {}) {
  container.innerHTML = `
    <h2 class="mb-pane-title">確認區</h2><p class="mb-pane-sub">辨識完成後請逐筆核對再送出</p>
    <div class="mb-toolbar">
      <button class="mb-btn" id="mb-noreceipt" type="button">＋ 無單據建帳</button>
      <button class="mb-btn refresh" id="mb-confirm-refresh" title="重整" aria-label="重整" type="button">↻</button>
    </div>
    <div id="mb-noreceipt-form"></div>
    <div class="mb-cardlist" id="mb-confirm-list"></div>
    <div class="mb-empty-state" id="mb-confirm-empty" style="display:none">確認區沒有待確認單據</div>`;
  container.querySelector('#mb-confirm-refresh').addEventListener('click', () => renderConfirmPane(container, { onCountChange }));

  const [{ data }, { data: cat }] = await Promise.all([listPending(), listCategories()]);
  const cats = cat.categories || [];

  container.querySelector('#mb-noreceipt').addEventListener('click', () => {
    showNoReceiptForm(container, cats, () => renderConfirmPane(container, { onCountChange }));
  });

  const list = container.querySelector('#mb-confirm-list');
  const items = data.expenses || [];
  const report = () => { if (onCountChange) onCountChange(list.querySelectorAll('.mb-card:not(.sent)').length); };
  items.forEach((e) => list.appendChild(cardFor(e, cats, report)));
  container.querySelector('#mb-confirm-empty').style.display = items.length ? 'none' : 'block';
  report();
}

// OCR 信心度燈號（後端 traffic_light：green/yellow/red）→ 縮圖右上角圓點顏色。
function dotClassFor(light) {
  return { green: 'ok', yellow: 'warn', red: 'bad' }[light] || 'ok';
}

function thumbWrapHtml(e, dotCls, dotTitle, pulse) {
  const dot = dotCls
    ? `<span class="mb-dot mb-dot-${dotCls}${pulse ? ' pulse' : ''}"${dotTitle ? ` title="${escapeHtml(dotTitle)}"` : ''}></span>`
    : '';
  if (e.thumb_url) {
    return `<span class="mb-thumb-wrap">
      <img src="${e.thumb_url}" loading="lazy" alt="收據縮圖" class="mb-thumb au-thumb" data-zoom="${escapeHtml(e.image_url || e.thumb_url)}">
      <span class="mb-zoom-badge" aria-hidden="true">🔍</span>
      ${dot}
    </span>`;
  }
  return `<span class="mb-thumb-wrap">
    <span class="mb-thumb placeholder" aria-hidden="true">${e.status === 'pending_ocr' ? '🕓' : '—'}</span>
    ${dot}
  </span>`;
}

// 建一張確認卡：pending_ocr 骨架卡／正常可編輯卡／ocr_failed 卡。
// change/submit/del/reocr 邏輯沿用原 showPendingView（table 版）45-127 行的做法。
function cardFor(e, cats, report) {
  const card = document.createElement('div');
  card.className = 'mb-card';
  card.dataset.id = String(e.id);

  if (e.status === 'pending_ocr') {
    card.innerHTML = `
      <div class="mb-card-head">
        ${thumbWrapHtml(e, 'warn', '辨識中', true)}
        <div class="mb-card-meta">
          <span class="mb-card-time">${escapeHtml(formatDateTimeTW(e.created_at))}</span>
        </div>
      </div>
      <div class="mb-status-strip pending">🕓 辨識中…（稍後按重整）</div>
      <div class="mb-skeleton"><i></i><i></i></div>`;
    wireThumbZoom(card);
    return card;
  }

  const ocrFailed = !!e.ocr_failed;
  const dotCls = dotClassFor(e.light);
  card.innerHTML = `
    <div class="mb-card-head">
      ${thumbWrapHtml(e, dotCls, lightLabel(e.light))}
      <div class="mb-card-meta">
        <span class="mb-card-time">${escapeHtml(formatDateTimeTW(e.created_at))}</span>
      </div>
    </div>
    <div class="mb-field">
      <input value="${escapeHtml(e.summary || '')}" data-f="summary" placeholder="摘要">
    </div>
    <div class="mb-field-row">
      <div class="mb-field"><select data-f="category"></select></div>
      <div class="mb-field mb-f-amt"><input value="${e.amount ?? ''}" inputmode="decimal" data-f="amount" class="mb-amt${(e.amount ?? 0) < 0 ? ' neg' : ''}"></div>
    </div>
    <div class="mb-field">
      <input value="${escapeHtml(e.note || '')}" maxlength="200" placeholder="備註（可留空）" data-f="note">
    </div>
    ${ocrFailed ? '<div class="mb-status-strip fail">⚠ OCR 失敗，請手動確認金額/分類</div>' : ''}
    <div class="mb-card-actions">
      <button class="mb-btn mb-btn-primary" data-act="submit" type="button">送出</button>
      ${ocrFailed ? '<button class="mb-btn mb-btn-ghost" data-act="reocr" type="button">重新辨識</button>' : ''}
      <button class="mb-btn mb-btn-danger" data-act="del" type="button">丟棄</button>
    </div>
    <div class="pd-row-err" data-f="err"></div>`;

  wireThumbZoom(card);

  const errEl = card.querySelector('[data-f="err"]');
  const setErr = (t) => { errEl.textContent = t || ''; };

  // 已成功存到後端的分類/備註；submit 只補送「還沒存成功或又改過」的欄位，
  // 避免與即時儲存重複送出 → 歷程重複記錄同一筆修改。inflight 追蹤即時儲存的 promise。
  let savedCat = e.category_id;
  let savedNote = e.note || '';
  let inflight = Promise.resolve();

  const catSelect = card.querySelector('[data-f="category"]');
  // 第三參數帶名稱：分類萬一不在選單裡也會補一個 selected option 保住原 id，不會靜默落到
  // 「未分類」再存回去。目前暫存區的 payload 還沒有 category_name（值是 undefined），所以
  // 隱藏分類在這裡仍會顯示成「未分類」——但這不是無解：要補的話不必動 serialize_expense
  // （那會影響所有端點），照 /expenses/submitted 的做法在該 route 內本地補欄位就好
  // （app/expenses/routes.py：查一次 Category 名稱後塞 row["category_name"]）。
  catSelect.innerHTML = categoryOptionsHtml(cats, e.category_id, e.category_name);
  catSelect.addEventListener('change', () => {
    setErr('');
    const categoryId = catSelect.value === '' ? null : Number(catSelect.value);
    // 即時修正、不阻塞送出；失敗要出聲，否則使用者以為已存
    inflight = (async () => {
      try {
        const { status } = await patchExpense(e.id, { category_id: categoryId });
        if (status === 200) savedCat = categoryId;
        else setErr('分類儲存失敗，送出前會再試一次');
      } catch { setErr('分類儲存失敗，送出前會再試一次'); }
    })();
  });

  const amtInput = card.querySelector('[data-f="amount"]');
  amtInput.addEventListener('input', () => {
    const parsed = parseAmountInput(amtInput.value);
    amtInput.classList.toggle('neg', parsed.valid && parsed.value < 0);
  });

  const noteInput = card.querySelector('[data-f="note"]');
  noteInput.addEventListener('change', () => {
    setErr('');
    inflight = (async () => {
      try {
        const { status } = await patchExpense(e.id, { note: noteInput.value });
        if (status === 200) savedNote = noteInput.value;
        else setErr('備註儲存失敗，送出前會再試一次');
      } catch { setErr('備註儲存失敗，送出前會再試一次'); }
    })();
  });

  const submitBtn = card.querySelector('[data-act="submit"]');
  submitBtn.addEventListener('click', () => withBusy(submitBtn, async () => {
    setErr('');
    const summary = card.querySelector('[data-f="summary"]').value;
    const parsed = parseAmountInput(card.querySelector('[data-f="amount"]').value);
    if (!parsed.valid) { setErr('金額格式不正確，請重新輸入'); return; }
    await inflight;   // 先等即時儲存完成，savedCat/savedNote 才是最新
    const curCat = catSelect.value === '' ? null : Number(catSelect.value);
    // summary/amount 無即時儲存故一律送；分類/備註只在尚未存成功或又改過時補送（免重複記錄）
    const patch = { summary, amount: parsed.value };
    if (curCat !== savedCat) patch.category_id = curCat;
    if (noteInput.value !== savedNote) patch.note = noteInput.value;
    try {
      await patchExpense(e.id, patch);
      const { status } = await submitExpense(e.id);
      if (status === 200) {
        card.remove();
        mbToast('已送出');
        report();
      } else {
        setErr(`送出失敗（代碼 ${status}），請稍後再試`);
      }
    } catch { setErr('送出失敗：連線異常，請確認網路後再試'); }
  }, '送出中…'));

  const delBtn = card.querySelector('[data-act="del"]');
  delBtn.addEventListener('click', () => withBusy(delBtn, async () => {
    setErr('');
    try {
      const { status } = await discardExpense(e.id);
      // 404＝這筆已經不在了（例如上一次丟棄其實成功了），對使用者而言就是丟棄完成，
      // 不該再報錯讓人以為刪不掉。
      if (status === 200 || status === 404) {
        card.remove();
        report();
      } else {
        setErr(`丟棄失敗（代碼 ${status}），請稍後再試`);
      }
    } catch { setErr('丟棄失敗：連線異常，請確認網路後再試'); }
  }, '丟棄中…'));

  const reBtn = card.querySelector('[data-act="reocr"]');
  if (reBtn) {
    reBtn.addEventListener('click', async () => {
      let accepted = false;
      await withBusy(reBtn, async () => {
        setErr('');
        try {
          const { status } = await reocrExpense(e.id);
          if (status === 202 || status === 200) {
            setErr('已送出重新辨識，稍後重整確認區查看');
            accepted = true;
          } else {
            setErr(`重新辨識失敗（代碼 ${status}），請稍後再試`);
          }
        } catch { setErr('重新辨識失敗：連線異常，請確認網路後再試'); }
      }, '辨識中…');
      // 送出成功後永久停用：withBusy 的 finally 已把 disabled 放回 false，故要排在它之後。
      if (accepted) reBtn.disabled = true;
    });
  }

  return card;
}

function wireThumbZoom(card) {
  const thumbEl = card.querySelector('.au-thumb');
  if (thumbEl && thumbEl.dataset.zoom) {
    thumbEl.addEventListener('click', () => openImageLightbox(thumbEl.dataset.zoom));
  }
}

// 無單據建帳表單卡：確認區內展開/收合，沿用 noReceipt API + 可選佐證照（Camera 記憶體不落地）。
function showNoReceiptForm(container, cats, onDone) {
  const formEl = container.querySelector('#mb-noreceipt-form');
  formEl.innerHTML = `
    <div class="mb-card mb-manual-card" id="mb-manual-card">
      <h3>無單據建帳</h3>
      <div class="mb-field"><input placeholder="摘要" id="mb-nr-summary"></div>
      <div class="mb-field-row">
        <div class="mb-field"><select id="mb-nr-category"></select></div>
        <div class="mb-field mb-f-amt"><input placeholder="金額" inputmode="decimal" id="mb-nr-amount" class="mb-amt"></div>
      </div>
      <div class="mb-field"><input placeholder="原因（選填）" id="mb-nr-reason"></div>
      <div class="nr-photo">
        <button class="mb-btn mb-btn-ghost mb-btn-sm" id="mb-nr-photo-btn" type="button">📷 拍照（選填）</button>
        <div id="mb-nr-cam" class="nr-cam" hidden>
          <video id="mb-nr-video" playsinline></video>
          <canvas id="mb-nr-canvas" hidden></canvas>
          <button class="mb-btn mb-btn-sm" id="mb-nr-shoot" type="button">拍下</button>
        </div>
        <div id="mb-nr-preview" class="nr-preview"></div>
      </div>
      <div class="mb-card-actions">
        <button class="mb-btn mb-btn-primary" id="mb-nr-submit" type="button">送出</button>
        <button class="mb-btn mb-btn-ghost" id="mb-nr-cancel" type="button">取消</button>
      </div>
      <div class="pd-row-err" id="mb-nr-err"></div>
    </div>`;
  formEl.querySelector('#mb-nr-category').innerHTML = categoryOptionsHtml(cats, null);
  const err = formEl.querySelector('#mb-nr-err');

  const amtInput = formEl.querySelector('#mb-nr-amount');
  amtInput.addEventListener('input', () => {
    const parsed = parseAmountInput(amtInput.value);
    amtInput.classList.toggle('neg', parsed.valid && parsed.value < 0);
  });

  // 可選附一張佐證照（沿用 Camera，記憶體不落地）
  let photo = null;
  const cam = new Camera(formEl.querySelector('#mb-nr-video'), formEl.querySelector('#mb-nr-canvas'), { facingMode: { ideal: 'environment' } });
  const camBox = formEl.querySelector('#mb-nr-cam');
  const preview = formEl.querySelector('#mb-nr-preview');
  const stopCam = () => { try { cam.stop(); } catch { /* noop */ } camBox.hidden = true; };
  formEl.querySelector('#mb-nr-photo-btn').addEventListener('click', async () => {
    err.textContent = '';
    camBox.hidden = false;
    try { await cam.start(); } catch { err.textContent = '無法開啟相機'; camBox.hidden = true; }
  });
  formEl.querySelector('#mb-nr-shoot').addEventListener('click', () => {
    photo = cam.capture();
    stopCam();
    preview.innerHTML = `<img src="${photo}" width="80" alt="佐證照">
      <button class="mb-btn mb-btn-ghost mb-btn-sm" id="mb-nr-photo-clear" type="button">移除</button>`;
    preview.querySelector('#mb-nr-photo-clear').addEventListener('click', () => {
      photo = null; preview.innerHTML = '';
    });
  });

  formEl.querySelector('#mb-nr-cancel').addEventListener('click', () => {
    stopCam(); formEl.innerHTML = '';
  });
  const nrSubmit = formEl.querySelector('#mb-nr-submit');
  nrSubmit.addEventListener('click', () => withBusy(nrSubmit, async () => {
    err.textContent = '';
    const summary = formEl.querySelector('#mb-nr-summary').value;
    const parsed = parseAmountInput(amtInput.value);
    if (!parsed.valid) { err.textContent = '金額格式不正確，請重新輸入'; return; }
    const reason = formEl.querySelector('#mb-nr-reason').value.trim();
    const catSelect = formEl.querySelector('#mb-nr-category');
    const categoryId = catSelect.value === '' ? null : Number(catSelect.value);
    const payload = {
      summary, amount: parsed.value, category_id: categoryId, reason,
    };
    if (photo) payload.image = photo;
    try {
      const { status } = await noReceipt(payload);
      if (status === 200) {
        stopCam();
        mbToast('已建立');
        onDone();
      } else {
        err.textContent = `建立失敗（代碼 ${status}），請稍後再試`;
      }
    } catch { err.textContent = '建立失敗：連線異常，請確認網路後再試'; }
  }, '送出中…'));
}
