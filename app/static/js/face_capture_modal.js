import { Camera } from './camera.js';

// 就地錄臉（比照 webapp）：在 mountEl 內「原地」開相機 + 確認/取消，出現在按下的「錄臉」鈕
// 正下方、同一張卡片內——不是彈窗、也不會跑到頁尾。回傳 Promise<dataURL|null>（取消回 null）。
// 影像不落地：只存記憶體、結束即停相機並清空 mountEl。
export function captureFaceInline(mountEl) {
  return new Promise((resolve) => {
    mountEl.innerHTML = `
      <div class="face-inline" style="display:flex;flex-direction:column;gap:8px;align-items:center;margin:8px 0;padding:8px;border:1px solid var(--wk-line-soft,#ccc);border-radius:10px;">
        <div class="face-inline-btns wk-toolbar-row" style="width:100%;justify-content:center;">
          <button type="button" class="wk-btn wk-btn-primary" data-fi="confirm">確認</button>
          <button type="button" class="wk-btn wk-btn-secondary" data-fi="cancel">取消</button>
        </div>
        <div class="face-inline-msg wk-msg" style="min-height:1.2em;"></div>
        <video class="face-inline-video ap-video" autoplay playsinline muted style="max-height:40vh;object-fit:cover;"></video>
        <canvas class="face-inline-canvas" style="display:none;"></canvas>
      </div>`;
    // 開啟時把相機區捲進畫面中央——無論它掛在頁面哪裡，使用者都會被帶到相機與按鈕前。
    try { mountEl.scrollIntoView({ block: 'center' }); } catch (e) { /* 舊瀏覽器忽略 */ }
    const vid = mountEl.querySelector('.face-inline-video');
    const cnv = mountEl.querySelector('.face-inline-canvas');
    const msg = mountEl.querySelector('.face-inline-msg');
    const cam = new Camera(vid, cnv);
    let settled = false;
    const done = (v) => {
      if (settled) return;
      settled = true;
      cam.stop();
      mountEl.innerHTML = '';
      resolve(v);
    };

    mountEl.querySelector('[data-fi="cancel"]').addEventListener('click', () => done(null));
    mountEl.querySelector('[data-fi="confirm"]').addEventListener('click', () => {
      const face = cam.capture();
      if (!face) { msg.textContent = '鏡頭還沒好，請稍候再按'; msg.style.color = '#c62828'; return; }
      done(face);
    });

    (async () => {
      try {
        await cam.start();
        msg.textContent = '對準鏡頭後按「確認」';
        msg.style.color = '#888';
      } catch (e) {
        msg.textContent = '無法開啟鏡頭'; msg.style.color = '#c62828';
      }
    })();
  });
}
