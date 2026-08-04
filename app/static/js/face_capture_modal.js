import { Camera } from './camera.js';
import { escapeHtml } from './admin_util.js';

// 彈出錄臉視窗：開相機→拍攝→確認/重拍。回傳擷取的 dataURL；取消回 null。
// 影像不落地：只存記憶體、關窗即停相機。獨立彈窗覆蓋整頁，避免被底下的帳號清單/表單/
// 另一層彈窗擠到畫面外（帳號頁與裝置核准建新帳號共用同一支）。
export function captureFaceViaModal(title = '錄臉') {
  return new Promise((resolve) => {
    const bd = document.createElement('div');
    bd.className = 'wk-modal-backdrop open';
    // max-height + 內容可捲：手機上相機預覽較高時，確保底部「拍攝/確認/取消」按鈕永遠看得到。
    bd.innerHTML = `<div class="wk-modal" role="dialog" aria-modal="true" style="display:flex;flex-direction:column;max-height:85vh;">
      <div class="wk-modal-head"><div class="wk-modal-title">${escapeHtml(title)}</div>
        <button class="wk-modal-x" type="button" aria-label="關閉">×</button></div>
      <div class="wk-modal-body" style="display:flex;flex-direction:column;gap:10px;align-items:center;overflow-y:auto;">
        <video id="fm-video" autoplay playsinline muted class="ap-video" style="display:none;max-height:48vh;object-fit:cover;"></video>
        <img id="fm-shot" alt="已擷取" style="display:none;max-width:100%;max-height:48vh;object-fit:contain;border-radius:8px;">
        <canvas id="fm-canvas" style="display:none;"></canvas>
        <div class="wk-msg" id="fm-msg" style="min-height:1.2em;"></div>
      </div>
      <div class="wk-modal-foot">
        <button class="wk-btn wk-btn-primary" id="fm-shoot" type="button">拍攝</button>
        <button class="wk-btn wk-btn-secondary" id="fm-retake" type="button" style="display:none;">重拍</button>
        <button class="wk-btn wk-btn-primary" id="fm-confirm" type="button" style="display:none;">確認</button>
        <button class="wk-btn wk-btn-secondary" id="fm-cancel" type="button">取消</button>
      </div></div>`;
    document.body.appendChild(bd);

    const vid = bd.querySelector('#fm-video');
    const cnv = bd.querySelector('#fm-canvas');
    const shot = bd.querySelector('#fm-shot');
    const fmMsg = bd.querySelector('#fm-msg');
    const btnShoot = bd.querySelector('#fm-shoot');
    const btnRetake = bd.querySelector('#fm-retake');
    const btnConfirm = bd.querySelector('#fm-confirm');
    const btnCancel = bd.querySelector('#fm-cancel');
    const localCam = new Camera(vid, cnv);
    let captured = null;

    const cleanup = () => { localCam.stop(); bd.remove(); document.removeEventListener('keydown', onKey); };
    const done = (val) => { cleanup(); resolve(val); };
    const onKey = (e) => { if (e.key === 'Escape') done(null); };
    document.addEventListener('keydown', onKey);

    async function startPreview() {
      captured = null;
      shot.style.display = 'none';
      btnRetake.style.display = 'none';
      btnConfirm.style.display = 'none';
      btnShoot.style.display = '';
      try {
        await localCam.start();
        vid.style.display = 'block';
        fmMsg.textContent = '對準鏡頭後按「拍攝」'; fmMsg.style.color = '#888';
      } catch (e) {
        fmMsg.textContent = '無法開啟鏡頭'; fmMsg.style.color = '#c62828';
        btnShoot.disabled = true;
      }
    }

    btnShoot.addEventListener('click', () => {
      captured = localCam.capture();
      if (!captured) { fmMsg.textContent = '擷取失敗，請重試'; fmMsg.style.color = '#c62828'; return; }
      localCam.stop();
      vid.style.display = 'none';
      shot.src = captured; shot.style.display = 'block';
      btnShoot.style.display = 'none';
      btnRetake.style.display = ''; btnConfirm.style.display = '';
      fmMsg.textContent = '確認這張，或重拍'; fmMsg.style.color = '#888';
    });
    btnRetake.addEventListener('click', startPreview);
    btnConfirm.addEventListener('click', () => { if (captured) done(captured); });
    btnCancel.addEventListener('click', () => done(null));
    bd.querySelector('.wk-modal-x').addEventListener('click', () => done(null));
    bd.addEventListener('click', (e) => { if (e.target === bd) done(null); });

    startPreview();
  });
}
