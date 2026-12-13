// === 安全转义与全端兼容基础库 ===
    function esc(str) {
      return String(str ?? '').replace(/[&<>"']/g, s => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
      }[s]));
    }
    function safeUrl(url) {
      try {
        const u = new URL(url);
        return (u.protocol === 'http:' || u.protocol === 'https:') ? u.href : '#';
      } catch { return '#'; }
    }
    function downloadBlob(blob, filename) {
      if (window.LocalBoxAndroid && typeof window.LocalBoxAndroid.beginSave === 'function') {
        if (typeof offerRelay === 'function' && blob && blob.size > 0 && !/^localbox-(backup|intel)/i.test(filename || '')) {
          offerRelay(blob, filename || 'output.bin');
        }
        (async () => {
          let saveId = '';
          try {
            saveId = window.LocalBoxAndroid.beginSave(filename, blob.type || 'application/octet-stream');
            if (!saveId) return;
            const bytes = new Uint8Array(await blob.arrayBuffer());
            const CHUNK = 48 * 1024;
            for (let off = 0; off < bytes.length; off += CHUNK) {
              const slice = bytes.subarray(off, Math.min(bytes.length, off + CHUNK));
              let bin = '';
              for (let i = 0; i < slice.length; i++) bin += String.fromCharCode(slice[i]);
              if (!window.LocalBoxAndroid.writeChunk(saveId, btoa(bin))) {
                saveId = '';
                return;
              }
            }
            window.LocalBoxAndroid.finishSave(saveId);
            saveId = '';
          } catch {
            if (saveId && typeof window.LocalBoxAndroid.abortSave === 'function') {
              window.LocalBoxAndroid.abortSave(saveId);
            }
          }
        })();
        return;
      }
      if (typeof offerRelay === 'function' && blob && blob.size > 0 && !/^localbox-(backup|intel)/i.test(filename || '')) {
        offerRelay(blob, filename || 'output.bin');
      }
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = filename; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 4000);
    }
    function utf8ToBase64(str) {
      const bytes = new TextEncoder().encode(str);
      let bin = '';
      bytes.forEach(b => { bin += String.fromCharCode(b); });
      return btoa(bin);
    }
    function base64ToUtf8(b64) {
      const bin = atob(b64.trim());
      const bytes = Uint8Array.from(bin, c => c.charCodeAt(0));
      return new TextDecoder().decode(bytes);
    }
    async function copyTextSafe(text) {
      if (!text) return false;
      if (window.LocalBoxAndroid && typeof window.LocalBoxAndroid.copyText === 'function') {
        try { return Boolean(window.LocalBoxAndroid.copyText(text)); } catch {}
      }
      if (navigator.clipboard && window.isSecureContext) {
        try { await navigator.clipboard.writeText(text); return true; } catch {}
      }
      const ta = document.createElement('textarea');
      ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.focus(); ta.select();
      let ok = false;
      try { ok = document.execCommand('copy'); } catch { ok = false; }
      document.body.removeChild(ta);
      return ok;
    }
    function generateUuidV4() {
      if (window.crypto && typeof crypto.randomUUID === 'function') return crypto.randomUUID();
      const bytes = new Uint8Array(16);
      if (window.crypto && typeof crypto.getRandomValues === 'function') crypto.getRandomValues(bytes);
      else for (let i = 0; i < 16; i++) bytes[i] = Math.floor(Math.random() * 256);
      bytes[6] = (bytes[6] & 0x0f) | 0x40;
      bytes[8] = (bytes[8] & 0x3f) | 0x80;
      const hex = Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
      return `${hex.slice(0,8)}-${hex.slice(8,12)}-${hex.slice(12,16)}-${hex.slice(16,20)}-${hex.slice(20)}`;
    }
    function sha256BytesFallback(bytes) {
      const K = [
        0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
        0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
        0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
        0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
        0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
        0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
        0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
        0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
      ];
      let H = [0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19];
      const bitLen = bytes.length * 8;
      const paddedLen = Math.ceil((bytes.length + 9) / 64) * 64;
      const padded = new Uint8Array(paddedLen);
      padded.set(bytes); padded[bytes.length] = 0x80;
      const dv = new DataView(padded.buffer);
      dv.setUint32(paddedLen - 8, Math.floor(bitLen / 0x100000000), false);
      dv.setUint32(paddedLen - 4, bitLen >>> 0, false);
      const W = new Uint32Array(64);
      const rotr = (x, n) => (x >>> n) | (x << (32 - n));
      for (let off = 0; off < paddedLen; off += 64) {
        for (let i = 0; i < 16; i++) W[i] = dv.getUint32(off + i * 4, false);
        for (let i = 16; i < 64; i++) {
          const s0 = rotr(W[i-15], 7) ^ rotr(W[i-15], 18) ^ (W[i-15] >>> 3);
          const s1 = rotr(W[i-2], 17) ^ rotr(W[i-2], 19) ^ (W[i-2] >>> 10);
          W[i] = (W[i-16] + s0 + W[i-7] + s1) >>> 0;
        }
        let [a, b, c, d, e, f, g, h] = H;
        for (let i = 0; i < 64; i++) {
          const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
          const ch = (e & f) ^ (~e & g);
          const t1 = (h + S1 + ch + K[i] + W[i]) >>> 0;
          const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
          const maj = (a & b) ^ (a & c) ^ (b & c);
          const t2 = (S0 + maj) >>> 0;
          h = g; g = f; f = e; e = (d + t1) >>> 0;
          d = c; c = b; b = a; a = (t1 + t2) >>> 0;
        }
        H = [(H[0]+a)>>>0,(H[1]+b)>>>0,(H[2]+c)>>>0,(H[3]+d)>>>0,(H[4]+e)>>>0,(H[5]+f)>>>0,(H[6]+g)>>>0,(H[7]+h)>>>0];
      }
      return H.map(v => v.toString(16).padStart(8, '0')).join('');
    }
    async function sha256BytesHex(bytes) {
      if (window.crypto && crypto.subtle && window.isSecureContext) {
        const buf = await crypto.subtle.digest('SHA-256', bytes);
        return Array.from(new Uint8Array(buf)).map(b => b.toString(16).padStart(2, '0')).join('');
      }
      return sha256BytesFallback(bytes);
    }
    async function sha256Hex(str) {
      return sha256BytesHex(new TextEncoder().encode(str));
    }

    // === 状态持久化 ===
    const STORE_KEY = 'localbox_state_v3';
    function sanitizeState(raw) {
      const read = Array.isArray(raw?.read) ? raw.read.filter(x => typeof x === 'string') : [];
      const starred = Array.isArray(raw?.starred) ? raw.starred.filter(x => typeof x === 'string') : [];
      const theme = raw?.theme === 'light' ? 'light' : 'dark';
      return { read, starred, theme };
    }
    let state = (() => {
      try { return sanitizeState(JSON.parse(localStorage.getItem(STORE_KEY) || 'null')); }
      catch { return { read: [], starred: [], theme: 'dark' }; }
    })();
    function saveState() {
      if (state.read.length > 1000) state.read = state.read.slice(-1000);
      localStorage.setItem(STORE_KEY, JSON.stringify(state));
    }
    document.documentElement.dataset.theme = state.theme;

    // === 导航与快捷键 ===
    const navBtns = document.querySelectorAll('.nav-btn');
    function switchView(name) {
      document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
      const target = document.getElementById('view-' + name);
      if (target) target.classList.add('active');
      navBtns.forEach(b => b.classList.toggle('active', b.dataset.view === name));
      if (name === 'share' && serverInfo) {
        if (!ensurePinIfNeeded()) return;
        loadClipboard().then((ok) => { if (ok) loadLanFiles(); });
      }
    }
    navBtns.forEach(b => b.addEventListener('click', () => switchView(b.dataset.view)));
    document.querySelectorAll('[data-view-jump]').forEach(b => b.addEventListener('click', () => switchView(b.dataset.viewJump)));

    document.getElementById('themeToggle').addEventListener('click', () => {
      state.theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = state.theme;
      saveState();
    });
    window.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        openCmdPalette();
      } else if (e.key === 'Escape') {
        if (document.getElementById('cmdBackdrop').classList.contains('open')) closeCmdPalette();
        else if (document.activeElement === document.getElementById('globalSearch')) {
          document.getElementById('globalSearch').value = '';
          renderIntel();
        }
      }
    });

    // === 本地服务探测与 PIN 辅助 ===
    let serverInfo = null;
    let cachedPin = sessionStorage.getItem('localbox_lan_pin') || '';

    function ensurePinIfNeeded() {
      if (serverInfo && serverInfo.auth_required && !cachedPin) {
        const input = window.prompt('局域网模式需要输入电脑终端显示的 8 位数字口令 (PIN):');
        if (!input) return false;
        const clean = input.trim();
        if (!/^\d{8}$/.test(clean)) {
          const msg = 'PIN 格式不正确：请输入电脑终端显示的 8 位纯数字。';
          const active = document.querySelector('.view.active')?.id || '';
          const map = {
            'view-intel': 'collectBanner',
            'view-search': 'searchStatus',
            'view-share': 'clipStatus',
            'view-img': 'ocrStatus',
            'view-settings': 'cfgStatus',
          };
          const el = document.getElementById(map[active] || 'cfgStatus');
          if (el) {
            if (el.id === 'collectBanner') el.style.display = 'block';
            el.textContent = msg;
          }
          return false;
        }
        cachedPin = clean;
        sessionStorage.setItem('localbox_lan_pin', cachedPin);
        startSseStream();
      }
      return true;
    }
    function apiHeaders(action) {
      const h = {};
      if (action) h['X-LocalBox-Action'] = action;
      if (cachedPin) h['X-LocalBox-Token'] = cachedPin;
      return h;
    }
    function clearPinOn401(res) {
      if (res.status === 401) {
        cachedPin = '';
        sessionStorage.removeItem('localbox_lan_pin');
        if (typeof stopSseStream === 'function') stopSseStream();
        return true;
      }
      return false;
    }

    function updateEnvStatus(localSrv) {
      if (window.LocalBoxAndroid) {
        const hasNativeOcr = typeof window.LocalBoxAndroid.beginOcr === 'function';
        document.getElementById('envStatus').textContent = [
          '运行形态: Android 独立离线 APK',
          '安全上下文: HTTPS 离线容器 (AES-256-GCM 可用)',
          `端侧离线 OCR: ${hasNativeOcr ? '已内置 (ML Kit 中英文，断网可用)' : '未启用'}`,
          '导出路径: Download/LocalBox/',
          '离线依赖包: 已内置 (pdf-lib / pdf.js / jsQR)'
        ].join(' | ');
        if (hasNativeOcr) {
          document.getElementById('ocrStatus').textContent = '安卓端侧离线 OCR (ML Kit 中英文) 已就绪，断网也可直接选图取字。';
        }
        return;
      }
      const secure = window.isSecureContext;
      const swOk = secure && ('serviceWorker' in navigator);
      const parts = [
        `协议上下文: ${secure ? '安全上下文 (HTTPS / localhost)' : '非安全局域网 HTTP（SHA-256/UUID/复制/QR 均已纯 JS 兼容）'}`,
        `PWA 离线安装: ${swOk ? '可用' : '需 GitHub Pages (HTTPS) 或 localhost 才支持'}`,
        `运行形态: ${localSrv ? (localSrv.lan_mode ? '本地服务 (局域网 PIN 保护)' : '本地服务 (本机安全模式)') : '静态托管 / PWA 模式'}`,
        `SearXNG: ${localSrv?.searxng_configured ? '已配置' : '未配置 (可选)'}`,
        `本地 OCR: ${localSrv ? (localSrv.ocr_available ? '已安装就绪' : '未安装 (可选)') : '需本地服务模式'}`,
        `本机 FFmpeg: ${localSrv ? (localSrv.ffmpeg_available ? '已就绪 (音视频工坊已解锁)' : '未安装 (可选)') : '需本地服务模式'}`,
        `离线依赖包: ${localSrv ? (localSrv.vendor_ready ? '已就绪 (可完全断网)' : '未下载 (可运行 fetch_vendor.py)') : '按需加载'}`
      ];
      document.getElementById('envStatus').textContent = parts.join(' | ');
    }
    updateEnvStatus(null);

    const triggerBtn = document.getElementById('triggerCollectBtn');
    const banner = document.getElementById('collectBanner');
    async function tryConsumeUrlPairCode() {
      const qs = new URLSearchParams(window.location.search);
      const code = (qs.get('pair') || '').trim();
      if (!code) return false;
      try {
        qs.delete('pair');
        const cleanUrl = window.location.pathname + (qs.toString() ? ('?' + qs.toString()) : '') + window.location.hash;
        window.history.replaceState({}, '', cleanUrl);
      } catch {}
      try {
        const res = await fetch('./api/pair/exchange', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-LocalBox-Action': 'pair_exchange' },
          body: JSON.stringify({ code }),
        });
        const d = await res.json().catch(() => ({}));
        if (res.ok && d.ok) {
          if (d.pin) {
            cachedPin = d.pin;
            sessionStorage.setItem('localbox_lan_pin', cachedPin);
          }
          document.getElementById('clipStatus').textContent = '扫码免密配对成功，已自动连接。';
          return true;
        }
        document.getElementById('clipStatus').textContent = d.message || '扫码配对码已失效，请重新扫码或手动输入 PIN。';
      } catch {}
      return false;
    }

    async function detectLocalServer() {
      try {
        const paired = await tryConsumeUrlPairCode();
        let res = await fetch('./api/status', { cache: 'no-store', headers: apiHeaders() });
        if (res.status === 401) {
          clearPinOn401(res);
          res = await fetch('./api/status', { cache: 'no-store' });
        }
        if (!res.ok) return;
        const st = await res.json();
        if (st.local_server) {
          serverInfo = st;
          triggerBtn.style.display = 'inline-block';
          document.getElementById('scrapeCard').style.display = 'block';
          document.getElementById('shareOfflineNotice').style.display = 'none';
          document.getElementById('shareLocalArea').style.display = 'block';
          if (st.searxng_configured) document.getElementById('chkSearxng').checked = true;
          document.getElementById('reindexDocsBtn').style.display = 'inline-block';
          document.getElementById('ocrStatus').textContent = st.ocr_available
            ? '本地离线 OCR 已就绪，可选择图片或在此页直接 Ctrl+V 粘贴截图。'
            : '本地服务已连接；首次使用 OCR 请运行 pip install -r requirements-ocr.txt。';
          if (st.ffmpeg_available) {
            document.getElementById('tool-media').style.display = 'block';
          }
          if (st.auth_required) document.getElementById('setPinBtn').style.display = 'inline-block';
          if (st.lan_mode && Array.isArray(st.lan_urls) && st.lan_urls.length) {
            const sel = document.getElementById('lanUrlSelect');
            sel.innerHTML = st.lan_urls.map(u => `<option value="${esc(u)}">${esc(u)}</option>`).join('');
            document.getElementById('lanQrCard').style.display = 'block';
          }
          updateEnvStatus(st);
          if (!st.auth_required || cachedPin) {
            startSseStream();
          }
          if (paired) {
            switchView('share');
          }
        }
      } catch {}
    }
    if (!window.LocalBoxAndroid) detectLocalServer();

    let bannerHideTimer = null;
    triggerBtn.addEventListener('click', async () => {
      if (!ensurePinIfNeeded()) return;
      if (bannerHideTimer) { clearTimeout(bannerHideTimer); bannerHideTimer = null; }
      triggerBtn.disabled = true;
      banner.style.display = 'block';
      banner.textContent = '正在执行本地采集与增量去重...';
      try {
        const res = await fetch('./api/trigger', { method: 'POST', headers: apiHeaders('trigger') });
        const data = await res.json().catch(() => ({}));
        if (clearPinOn401(res)) { banner.textContent = data.message || 'PIN 错误，请重试。'; triggerBtn.disabled = false; return; }
        if (!res.ok) { banner.textContent = data.message || `触发失败 (${res.status})`; triggerBtn.disabled = false; return; }
        let polls = 0;
        const timer = setInterval(async () => {
          polls += 1;
          try {
            const sr = await fetch('./api/status', { cache: 'no-store', headers: apiHeaders() });
            if (clearPinOn401(sr)) { clearInterval(timer); triggerBtn.disabled = false; banner.textContent = 'PIN 已失效，请重新输入后手动刷新列表。'; return; }
            if (!sr.ok) throw new Error(`HTTP ${sr.status}`);
            const st = await sr.json();
            if (!('running' in st)) {
              clearInterval(timer);
              triggerBtn.disabled = false;
              banner.textContent = '采集已启动，但 PIN 会话已失效，请稍后手动刷新列表。';
              return;
            }
            if (!st.running) {
              clearInterval(timer);
              triggerBtn.disabled = false;
              banner.textContent = st.last_exit_code === 0 ? '采集完成，已刷新列表。' : ('采集异常: ' + (st.last_log || '请查看终端日志').slice(-180));
              await loadIntel();
              bannerHideTimer = setTimeout(() => { banner.style.display = 'none'; bannerHideTimer = null; }, 6000);
            } else if (polls > 260) {
              clearInterval(timer);
              triggerBtn.disabled = false;
              banner.textContent = '采集时间较长，已停止轮询，请稍后手动点刷新。';
            }
          } catch (pollErr) {
            clearInterval(timer); triggerBtn.disabled = false;
            banner.textContent = '服务连接中断: ' + pollErr.message;
          }
        }, 1200);
      } catch (err) { banner.textContent = '请求失败: ' + err.message; triggerBtn.disabled = false; }
    });

    // === 单页即抓 ===
    document.getElementById('scrapeBtn').addEventListener('click', async (e) => {
      const btn = e.currentTarget;
      const url = document.getElementById('scrapeUrlIn').value.trim();
      const meta = document.getElementById('scrapeMeta');
      const out = document.getElementById('scrapeOut');
      const cp = document.getElementById('copyScrapeBtn');
      if (!url) { meta.textContent = '请先输入网页链接。'; return; }
      if (!ensurePinIfNeeded()) return;
      btn.disabled = true;
      meta.textContent = '正在抓取并清洗网页...';
      try {
        const res = await fetch('./api/scrape', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', ...apiHeaders('scrape') },
          body: JSON.stringify({ url }),
        });
        const data = await res.json().catch(() => ({}));
        if (clearPinOn401(res)) { meta.textContent = data.message || 'PIN 错误'; return; }
        if (!res.ok || !data.ok) { meta.textContent = '抓取失败: ' + (data.message || res.status); return; }
        lastScrapeData = { url: data.url || url, title: data.title || url, content: data.content || '' };
        meta.textContent = `[${data.mode}] ${data.title} (${(data.content || '').length} 字)`;
        out.style.display = 'block';
        out.value = data.content || '';
        cp.style.display = 'inline-block';
        document.getElementById('saveArchiveBtn').style.display = 'inline-block';
      } catch (err) { meta.textContent = '抓取失败: ' + err.message; }
      finally { btn.disabled = false; }
    });
    document.getElementById('copyScrapeBtn').addEventListener('click', async (e) => {
      const ok = await copyTextSafe(document.getElementById('scrapeOut').value);
      e.target.textContent = ok ? '已复制' : '失败';
      setTimeout(() => { e.target.textContent = '复制正文'; }, 1200);
    });

    // === 情报流 ===
    let intelItems = [];
    let currentFiltered = [];
    const REMOTE_BRIEFS_KEY = 'localbox_remote_briefs_url';
    const CACHED_BRIEFS_KEY = 'localbox_cached_remote_briefs';
    const remoteBriefsIn = document.getElementById('remoteBriefsIn');
    remoteBriefsIn.value = localStorage.getItem(REMOTE_BRIEFS_KEY) || '';
    document.getElementById('saveRemoteBriefsBtn').addEventListener('click', () => {
      const raw = remoteBriefsIn.value.trim();
      const st = document.getElementById('remoteBriefsStatus');
      if (raw) {
        try {
          const parsed = new URL(raw);
          if (window.LocalBoxAndroid) {
            if (parsed.protocol !== 'https:') {
              st.textContent = '安卓离线 APK 仅支持 https:// 远程同步地址（如 GitHub Pages）。';
              return;
            }
          } else if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
            throw new Error('protocol');
          }
        } catch {
          st.textContent = '请输入合法的 http:// 或 https:// 地址。';
          return;
        }
      }
      if (raw) localStorage.setItem(REMOTE_BRIEFS_KEY, raw);
      else localStorage.removeItem(REMOTE_BRIEFS_KEY);
      st.textContent = raw ? '已保存远程地址，正在刷新情报...' : '已清空远程地址，改回读取本地数据。';
      loadIntel();
    });

    async function loadIntel() {
      try {
        const remoteUrl = (localStorage.getItem(REMOTE_BRIEFS_KEY) || '').trim();
        let data = null;
        if (remoteUrl) {
          try {
            const rr = await fetch(remoteUrl, { cache: 'no-cache' });
            if (rr.ok) {
              data = await rr.json();
              try { localStorage.setItem(CACHED_BRIEFS_KEY, JSON.stringify(data)); } catch {}
              document.getElementById('remoteBriefsStatus').textContent = '已从远程地址同步最新情报。';
            }
          } catch {
            try {
              const cached = JSON.parse(localStorage.getItem(CACHED_BRIEFS_KEY) || 'null');
              if (cached && Array.isArray(cached.items)) {
                data = cached;
                document.getElementById('remoteBriefsStatus').textContent = '离线模式：已加载上次同步的本地缓存快照。';
              }
            } catch {}
          }
        }
        if (!data) {
          const res = await fetch('./data/briefs.json', { cache: 'no-cache' });
          if (!res.ok) throw new Error(`HTTP ${res.status}`);
          data = await res.json();
        }
        intelItems = Array.isArray(data.items) ? data.items.map(i => ({ ...i, category: i.category || '未分类' })) : [];
        const updated = data.updated_at ? new Date(data.updated_at).toLocaleString() : '--';
        document.getElementById('intelMeta').textContent = `${intelItems.length}/${data.db_total ?? intelItems.length} 条 · ${updated}`;
        const cats = [...new Set(intelItems.map(i => i.category).filter(Boolean))];
        const sel = document.getElementById('catFilter');
        const prevCat = sel.value;
        sel.innerHTML = '<option value="ALL">全部分类</option>' + cats.map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join('');
        if (cats.includes(prevCat)) sel.value = prevCat;
        renderSourceStatus(Array.isArray(data.sources) ? data.sources : []);
        renderIntel();
      } catch {
        document.getElementById('intelList').innerHTML = '<div class="card mono">读取 data/briefs.json 失败，请双击 start.bat 或通过 HTTP 服务打开。</div>';
      }
    }
    function renderSourceStatus(sources) {
      const box = document.getElementById('sourceStatusList');
      if (!sources.length) { box.textContent = '暂无源状态记录。'; return; }
      box.innerHTML = sources.map(s => `
        <div class="file-row">
          <span>${esc(s.name)} <span class="muted">[${esc(s.type)}]</span></span>
          <span>
            <span class="tag ${s.status === 'ok' || s.status === '304' ? 'tag-ok' : (s.status === 'error' ? 'tag-err' : '')}">${esc(s.status)}</span>
            ${s.status === 'ok' ? `拉取 ${s.fetched} / 新增 ${s.added}` : esc(s.message || '')}
          </span>
        </div>
      `).join('');
    }
    function renderIntel() {
      const q = document.getElementById('globalSearch').value.trim().toLowerCase();
      const cat = document.getElementById('catFilter').value;
      const st = document.getElementById('stateFilter').value;
      const sort = document.getElementById('sortFilter').value;
      let list = intelItems.filter(i => {
        if (cat !== 'ALL' && i.category !== cat) return false;
        if (st === 'UNREAD' && state.read.includes(i.id)) return false;
        if (st === 'STARRED' && !state.starred.includes(i.id)) return false;
        if (st === 'HIGH' && Number(i.score || 0) < 7) return false;
        if (!q) return true;
        return ((i.title || '') + ' ' + (i.summary || '') + ' ' + (i.ai_summary || '') + ' ' + (i.tags || []).join(' ')).toLowerCase().includes(q);
      });
      if (sort === 'SCORE') list = [...list].sort((a, b) => (b.score || 0) - (a.score || 0));
      currentFiltered = list;
      document.getElementById('intelList').innerHTML = list.map(i => {
        const isRead = state.read.includes(i.id);
        const isStar = state.starred.includes(i.id);
        const href = safeUrl(i.url);
        return `
        <article class="card ${isRead ? 'is-read' : ''}" data-id="${esc(i.id)}">
          <div class="item-meta mono">
            <div class="meta-left">
              <span>${esc(i.source)}</span>
              <span class="tag">${esc(i.category)}</span>
              <span class="tag">评分 ${esc(i.score ?? 5)}</span>
              ${(i.tags || []).map(t => `<span class="tag">#${esc(t)}</span>`).join('')}
            </div>
            <div class="meta-left">
              <button class="btn" data-action="star" data-id="${esc(i.id)}">${isStar ? '已收藏' : '收藏'}</button>
              <button class="btn" data-action="read" data-id="${esc(i.id)}">${isRead ? '标为未读' : '已读'}</button>
            </div>
          </div>
          <a class="item-title" data-action="open" data-id="${esc(i.id)}" href="${esc(href)}" target="_blank" rel="noopener noreferrer">${esc(i.title)}</a>
          <div class="item-summary">${esc(i.summary || '')}</div>
          ${i.ai_summary ? `<div class="ai-box">${esc(i.ai_summary)}</div>` : ''}
        </article>`;
      }).join('') || '<div class="card mono">无匹配情报</div>';
    }
    document.getElementById('intelList').addEventListener('click', (e) => {
      const el = e.target.closest('[data-action]');
      if (!el) return;
      const { action, id } = el.dataset;
      if (action === 'star') {
        state.starred = state.starred.includes(id) ? state.starred.filter(x => x !== id) : [...state.starred, id];
        saveState(); renderIntel();
      } else if (action === 'read') {
        state.read = state.read.includes(id) ? state.read.filter(x => x !== id) : [...state.read, id];
        saveState(); renderIntel();
      } else if (action === 'open' && !state.read.includes(id)) {
        state.read.push(id); saveState(); renderIntel();
      }
    });
    document.getElementById('markAllReadBtn').addEventListener('click', () => {
      const set = new Set(state.read);
      currentFiltered.forEach(i => set.add(i.id));
      state.read = [...set]; saveState(); renderIntel();
    });
    document.getElementById('exportMdBtn').addEventListener('click', () => {
      const md = ['# 筛选情报导出', ''].concat(
        currentFiltered.map(i => `- **[${i.category}]** [${i.title}](${i.url}) (评分 ${i.score ?? 5})\n  > ${i.ai_summary || i.summary || ''}`)
      ).join('\n');
      downloadBlob(new Blob([md], { type: 'text/markdown;charset=utf-8' }), 'briefs-export.md');
    });
    ['globalSearch', 'catFilter', 'stateFilter', 'sortFilter'].forEach(id => {
      document.getElementById(id).addEventListener('input', renderIntel);
      document.getElementById(id).addEventListener('change', renderIntel);
    });
    document.getElementById('reloadIntel').addEventListener('click', loadIntel);
    loadIntel();

    // === 联邦聚合搜索引擎（本地代理 + 静态 CORS 双模式兼容） ===
    const JUMP_URLS = {
      bing: q => `https://www.bing.com/search?q=${encodeURIComponent(q)}`,
      google: q => `https://www.google.com/search?q=${encodeURIComponent(q)}`,
      ddg: q => `https://duckduckgo.com/?q=${encodeURIComponent(q)}`,
      github: q => `https://github.com/search?q=${encodeURIComponent(q)}&type=repositories&s=stars`,
      fdroid: q => `https://search.f-droid.org/?q=${encodeURIComponent(q)}`,
      alt: q => `https://alternativeto.net/browse/search/?q=${encodeURIComponent(q)}`,
      v2ex: q => `https://www.google.com/search?q=${encodeURIComponent('site:v2ex.com ' + q)}`,
    };
    document.querySelectorAll('[data-jump]').forEach(btn => {
      btn.addEventListener('click', () => {
        const q = document.getElementById('metaQuery').value.trim();
        if (!q) { document.getElementById('searchStatus').textContent = '请先输入搜索词。'; return; }
        const targetUrl = JUMP_URLS[btn.dataset.jump](q);
        if (window.LocalBoxAndroid && typeof window.LocalBoxAndroid.openExternal === 'function') {
          window.LocalBoxAndroid.openExternal(targetUrl);
        } else {
          window.open(targetUrl, '_blank', 'noopener,noreferrer');
        }
      });
    });

    async function runMetaSearch() {
      const q = document.getElementById('metaQuery').value.trim();
      const status = document.getElementById('searchStatus');
      const box = document.getElementById('searchResults');
      if (!q) { status.textContent = '请输入搜索关键词。'; return; }
      const engines = Array.from(document.querySelectorAll('.eng-chk:checked')).map(c => c.value);
      if (!engines.length) { status.textContent = '请至少勾选 1 个搜索引擎。'; return; }

      status.textContent = `正在并发搜索 [${engines.join(', ')}]...`;
      box.innerHTML = '';

      let results = [];
      let errors = {};

      if (serverInfo) {
        if (!ensurePinIfNeeded()) return;
        try {
          const qs = new URLSearchParams({ q, engines: engines.join(',') });
          const res = await fetch('./api/search?' + qs.toString(), { cache: 'no-store', headers: apiHeaders() });
          const data = await res.json().catch(() => ({}));
          if (clearPinOn401(res)) { status.textContent = data.error || 'PIN 错误，请重试。'; return; }
          if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
          results = data.results || [];
          errors = data.errors || {};
        } catch (err) {
          status.textContent = '搜索失败: ' + err.message;
          return;
        }
      } else {
        // GitHub Pages 静态托管降级：客户端直连本地 JSON + GitHub/HN 公开 CORS API
        const tasks = [];
        if (engines.includes('local')) {
          const ql = q.toLowerCase();
          intelItems.forEach(i => {
            if (((i.title || '') + ' ' + (i.summary || '') + ' ' + (i.tags || []).join(' ')).toLowerCase().includes(ql)) {
              results.push({ engine: 'local', title: i.title, url: i.url, summary: i.ai_summary || i.summary || '', meta: `${i.source} · ${i.category}` });
            }
          });
        }
        if (engines.includes('github')) {
          tasks.push(
            fetch(`https://api.github.com/search/repositories?q=${encodeURIComponent(q)}&sort=stars&per_page=10`)
              .then(async r => {
                if (!r.ok) throw new Error(r.status === 403 ? 'GitHub 匿名速率受限 (403)' : `HTTP ${r.status}`);
                return r.json();
              }).then(d => {
                (d.items || []).forEach(r => results.push({
                  engine: 'github', title: r.full_name, url: r.html_url,
                  summary: r.description || '', meta: `★ ${(r.stargazers_count || 0).toLocaleString()} · ${r.language || '未知'}`
                }));
              }).catch(e => { errors.github = e.message; })
          );
        }
        if (engines.includes('hn')) {
          tasks.push(
            fetch(`https://hn.algolia.com/api/v1/search?query=${encodeURIComponent(q)}&hitsPerPage=10`)
              .then(async r => {
                if (!r.ok) throw new Error(`HTTP ${r.status}`);
                return r.json();
              }).then(d => {
                (d.hits || []).forEach(h => {
                  if (!h.title) return;
                  results.push({
                    engine: 'hn', title: h.title, url: h.url || `https://news.ycombinator.com/item?id=${h.objectID}`,
                    summary: `https://news.ycombinator.com/item?id=${h.objectID}`, meta: `${h.points || 0} 赞 · ${h.num_comments || 0} 评论`
                  });
                });
              }).catch(e => { errors.hn = e.message; })
          );
        }
        if (engines.includes('docs')) errors.docs = '本地文档检索需运行 start.bat 本地模式';
        if (engines.includes('fdroid')) errors.fdroid = 'F-Droid 需本地模式代理，或点上方 F-Droid 直达按钮';
        if (engines.includes('searxng')) errors.searxng = 'SearXNG 需本地模式代理';
        await Promise.all(tasks);
      }

      const errKeys = Object.keys(errors);
      status.textContent = `共命中 ${results.length} 条结果` + (errKeys.length ? ` | 部分源提示: ${errKeys.map(k => `${k}(${errors[k]})`).join('; ')}` : '');
      box.innerHTML = results.map(r => `
        <article class="card">
          <div class="item-meta mono">
            <span class="tag">${esc(r.engine.toUpperCase())}</span>
            <span>${esc(r.meta || '')}</span>
          </div>
          ${r.url ? `<a class="item-title" href="${esc(safeUrl(r.url))}" target="_blank" rel="noopener noreferrer">${esc(r.title)}</a>` : `<div class="item-title">${esc(r.title)}</div>`}
          <div class="item-summary">${esc(r.summary || '')}</div>
        </article>
      `).join('') || '<div class="card mono">未找到匹配结果，可尝试点击上方外链引擎直达。</div>';
    }
    document.getElementById('metaSearchBtn').addEventListener('click', runMetaSearch);
    document.getElementById('metaQuery').addEventListener('keydown', (e) => { if (e.key === 'Enter') runMetaSearch(); });

    // === 局域网快传 & 共享剪贴板 ===
    async function loadClipboard() {
      if (!serverInfo || !ensurePinIfNeeded()) return false;
      const st = document.getElementById('clipStatus');
      try {
        const res = await fetch('./api/clip', { cache: 'no-store', headers: apiHeaders() });
        const d = await res.json().catch(() => ({}));
        if (clearPinOn401(res)) { st.textContent = d.error || 'PIN 错误'; return false; }
        if (!res.ok) throw new Error(d.error || d.message || `HTTP ${res.status}`);
        document.getElementById('clipText').value = d.text || '';
        renderClipHistory(d.history || []);
        st.textContent = d.updated_at ? `已拉取 (${new Date(d.updated_at).toLocaleTimeString()})` : '剪贴板为空';
        return true;
      } catch (e) { st.textContent = '拉取失败: ' + e.message; return false; }
    }
    document.getElementById('clipLoadBtn').addEventListener('click', loadClipboard);
    document.getElementById('clipSaveBtn').addEventListener('click', async () => {
      if (!serverInfo || !ensurePinIfNeeded()) return;
      const st = document.getElementById('clipStatus');
      const payloadStr = JSON.stringify({ text: document.getElementById('clipText').value });
      if (new Blob([payloadStr]).size > 512 * 1024) {
        st.textContent = '剪贴板内容超过 512KB 上限，大文本请改用下方文件快传。';
        return;
      }
      try {
        const res = await fetch('./api/clip', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', ...apiHeaders('clip') },
          body: payloadStr,
        });
        const d = await res.json().catch(() => ({}));
        if (clearPinOn401(res)) { st.textContent = d.message || 'PIN 错误'; return; }
        if (!res.ok) throw new Error(d.message || res.status);
        if (Array.isArray(d.history)) renderClipHistory(d.history);
        st.textContent = `已同步 (${d.length} 字)`;
      } catch (e) { st.textContent = '同步失败: ' + e.message; }
    });
    document.getElementById('clipCopyBtn').addEventListener('click', async (e) => {
      const ok = await copyTextSafe(document.getElementById('clipText').value);
      e.target.textContent = ok ? '已复制' : '失败';
      setTimeout(() => { e.target.textContent = '复制内容'; }, 1200);
    });

    async function loadLanFiles() {
      if (!serverInfo || !ensurePinIfNeeded()) return false;
      const box = document.getElementById('lanFileList');
      try {
        const res = await fetch('./api/files', { cache: 'no-store', headers: apiHeaders() });
        const d = await res.json().catch(() => ({}));
        if (clearPinOn401(res)) { box.innerHTML = `<div class="mono muted">${esc(d.error || 'PIN 错误')}</div>`; return false; }
        if (!res.ok) throw new Error(d.error || d.message || `HTTP ${res.status}`);
        const files = d.files || [];
        box.innerHTML = files.map(f => `
          <div class="file-row mono">
            <span>${esc(f.name)} <span class="muted">(${(f.size/1024).toFixed(1)} KB)</span></span>
            <div class="meta-left">
              <button class="btn" data-lanop="dl" data-name="${esc(f.name)}">下载</button>
              <button class="btn" data-lanop="del" data-name="${esc(f.name)}">删除</button>
            </div>
          </div>
        `).join('') || '<div class="mono muted">暂无共享文件。</div>';
      } catch (e) { box.innerHTML = `<div class="mono muted">加载失败: ${esc(e.message)}</div>`; }
    }
    function xhrUploadWithProgress(url, headers, blob, onProgress, responseType = 'json', timeoutMs = 180000) {
      return new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open('POST', url, true);
        xhr.timeout = timeoutMs;
        xhr.responseType = responseType === 'blob' ? 'blob' : 'text';
        Object.entries(headers || {}).forEach(([k, v]) => xhr.setRequestHeader(k, v));
        if (xhr.upload && typeof onProgress === 'function') {
          xhr.upload.onprogress = (ev) => {
            if (ev.lengthComputable && ev.total > 0) {
              onProgress(Math.min(100, Math.round((ev.loaded / ev.total) * 100)), ev.loaded, ev.total);
            }
          };
        }
        xhr.onload = () => resolve({
          status: xhr.status,
          ok: xhr.status >= 200 && xhr.status < 300,
          response: xhr.response,
          getHeader: (name) => xhr.getResponseHeader(name),
        });
        xhr.onerror = () => reject(new Error('网络连接中断'));
        xhr.ontimeout = () => reject(new Error('请求超时'));
        xhr.send(blob);
      });
    }

    async function uploadLanFiles(fileList) {
      if (!serverInfo || !ensurePinIfNeeded()) return;
      const st = document.getElementById('lanUploadStatus');
      const wrap = document.getElementById('lanUploadProgWrap');
      const bar = document.getElementById('lanUploadProgBar');
      const files = Array.from(fileList);
      if (!files.length) return;
      wrap.style.display = 'block';
      bar.style.width = '0%';
      let okCnt = 0;
      try {
        for (let idx = 0; idx < files.length; idx++) {
          const f = files[idx];
          if (f.size > 100 * 1024 * 1024) {
            st.textContent = `已跳过 (${f.name}): 超过 100MB 单文件上限`;
            continue;
          }
          bar.style.width = '0%';
          st.textContent = `[${idx + 1}/${files.length}] 正在上传 ${f.name} (0%)...`;
          try {
            const res = await xhrUploadWithProgress(
              './api/files',
              { 'X-Filename': encodeURIComponent(f.name), ...apiHeaders('upload') },
              f,
              (pct, loaded, total) => {
                bar.style.width = pct + '%';
                st.textContent = `[${idx + 1}/${files.length}] 正在上传 ${f.name}: ${pct}% (${(loaded / 1048576).toFixed(1)}/${(total / 1048576).toFixed(1)} MB)`;
              },
              'text'
            );
            let d = {};
            try { d = JSON.parse(res.response || '{}'); } catch {}
            if (clearPinOn401(res)) { st.textContent = d.message || 'PIN 错误'; return; }
            if (!res.ok) throw new Error(d.message || res.status);
            bar.style.width = '100%';
            okCnt += 1;
            st.textContent = `[${idx + 1}/${files.length}] 已上传: ${d.name}`;
          } catch (e) { st.textContent = `上传失败 (${f.name}): ${e.message}`; }
        }
        if (okCnt > 0) st.textContent = `完成：成功上传 ${okCnt}/${files.length} 个文件`;
        await loadLanFiles();
      } finally {
        setTimeout(() => { wrap.style.display = 'none'; bar.style.width = '0%'; }, 900);
      }
    }
    document.getElementById('lanZipBtn').addEventListener('click', async (ev) => {
      const btn = ev.currentTarget;
      const st = document.getElementById('lanUploadStatus');
      if (!serverInfo || !ensurePinIfNeeded()) return;
      btn.disabled = true;
      st.textContent = '正在打包共享文件为 ZIP...';
      try {
        const res = await fetch('./api/files-zip', { cache: 'no-store', headers: apiHeaders() });
        if (clearPinOn401(res)) { st.textContent = 'PIN 错误'; return; }
        if (!res.ok) {
          const d = await res.json().catch(() => ({}));
          throw new Error(d.error || `HTTP ${res.status}`);
        }
        const blob = await res.blob();
        downloadBlob(blob, 'localbox-share-bundle.zip');
        st.textContent = `打包下载完成 (${(blob.size / 1024).toFixed(1)} KB)`;
      } catch (e) { st.textContent = '打包失败: ' + e.message; }
      finally { btn.disabled = false; }
    });
    const lanDrop = document.getElementById('lanDrop');
    const lanInput = document.getElementById('lanFileInput');
    lanDrop.addEventListener('click', () => lanInput.click());
    lanInput.addEventListener('change', (e) => { uploadLanFiles(e.target.files); e.target.value = ''; });
    lanDrop.addEventListener('dragover', (e) => { e.preventDefault(); lanDrop.classList.add('dragover'); });
    lanDrop.addEventListener('dragleave', () => lanDrop.classList.remove('dragover'));
    lanDrop.addEventListener('drop', (e) => { e.preventDefault(); lanDrop.classList.remove('dragover'); uploadLanFiles(e.dataTransfer.files); });
    document.getElementById('lanRefreshBtn').addEventListener('click', loadLanFiles);
    document.getElementById('lanFileList').addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-lanop]');
      if (!btn || btn.disabled || !ensurePinIfNeeded()) return;
      const { lanop, name } = btn.dataset;
      const st = document.getElementById('lanUploadStatus');
      btn.disabled = true;
      try {
        if (lanop === 'dl') {
          const res = await fetch('./api/files/' + encodeURIComponent(name), { headers: apiHeaders() });
          if (clearPinOn401(res)) {
            const d = await res.json().catch(() => ({}));
            st.textContent = d.error || 'PIN 错误或已过期，请重试。';
            return;
          }
          if (!res.ok) { st.textContent = '下载失败: HTTP ' + res.status; return; }
          downloadBlob(await res.blob(), name);
        } else if (lanop === 'del') {
          const res = await fetch('./api/files/' + encodeURIComponent(name), { method: 'DELETE', headers: apiHeaders('delete') });
          const d = await res.json().catch(() => ({}));
          if (clearPinOn401(res)) { st.textContent = d.message || 'PIN 错误，请重试。'; return; }
          if (!res.ok) { st.textContent = d.message || ('删除失败: HTTP ' + res.status); return; }
          st.textContent = `已删除: ${name}`;
          await loadLanFiles();
        }
      } catch (err) {
        st.textContent = '操作失败: ' + err.message;
      } finally {
        btn.disabled = false;
      }
    });

    // === 批量图片压缩与缩放 ===
    let selectedImages = [];
    const imgDrop = document.getElementById('imgDrop');
    const imgInput = document.getElementById('imgInput');
    function setImgFiles(fileList) {
      selectedImages = Array.from(fileList).filter(f => f.type.startsWith('image/') || /\.(png|jpe?g|webp|bmp|gif)$/i.test(f.name));
      document.getElementById('imgResult').textContent = selectedImages.length ? `已选择 ${selectedImages.length} 张图片，点击“开始转换”。` : '未选择有效图片。';
    }
    imgDrop.addEventListener('click', () => imgInput.click());
    imgInput.addEventListener('change', (e) => { setImgFiles(e.target.files); e.target.value = ''; });
    imgDrop.addEventListener('dragover', (e) => { e.preventDefault(); imgDrop.classList.add('dragover'); });
    imgDrop.addEventListener('dragleave', () => imgDrop.classList.remove('dragover'));
    imgDrop.addEventListener('drop', (e) => { e.preventDefault(); imgDrop.classList.remove('dragover'); setImgFiles(e.dataTransfer.files); });

    document.getElementById('imgRun').addEventListener('click', async (ev) => {
      const _btn = ev.currentTarget; if (_btn.disabled) return; _btn.disabled = true;
      try {
      const outEl = document.getElementById('imgResult');
      if (!selectedImages.length) { outEl.textContent = '请先选择至少 1 张图片。'; return; }
      const fmt = document.getElementById('imgFormat').value;
      const ext = fmt.split('/')[1];
      const quality = Math.min(1, Math.max(0.1, Number(document.getElementById('imgQuality').value) / 100));
      const maxW = Math.max(0, Number(document.getElementById('imgMaxW').value) || 0);
      const logs = [];
      outEl.textContent = '正在本地转换...';
      for (const file of selectedImages) {
        const srcUrl = URL.createObjectURL(file);
        try {
          const blob = await new Promise((resolve, reject) => {
            let settled = false;
            const done = (fn, arg) => { if (settled) return; settled = true; clearTimeout(timer); fn(arg); };
            const timer = setTimeout(() => done(reject, new Error('单图处理超时 (15s)')), 15000);
            const img = new Image();
            img.onload = () => {
              try {
                let w = Math.max(1, img.width), h = Math.max(1, img.height);
                if (maxW > 0 && w > maxW) { h = Math.max(1, Math.round(h * (maxW / w))); w = maxW; }
                const canvas = document.createElement('canvas');
                canvas.width = w; canvas.height = h;
                const ctx = canvas.getContext('2d');
                if (!ctx) { done(reject, new Error('Canvas 初始化失败')); return; }
                if (fmt === 'image/jpeg') {
                  ctx.fillStyle = '#ffffff';
                  ctx.fillRect(0, 0, w, h);
                }
                ctx.drawImage(img, 0, 0, w, h);
                canvas.toBlob(b => b ? done(resolve, b) : done(reject, new Error('编码为空')), fmt, quality);
              } catch (ex) { done(reject, ex); }
            };
            img.onerror = () => done(reject, new Error('图片损坏或无法解码'));
            img.src = srcUrl;
          });
          downloadBlob(blob, file.name.replace(/\.[^.]+$/, '') + '.' + ext);
          if (selectedImages.length > 1) await new Promise(res => setTimeout(res, 100));
          const ratio = ((1 - blob.size / Math.max(1, file.size)) * 100).toFixed(1);
          logs.push(`[OK] ${file.name}: ${(file.size/1024).toFixed(1)}KB -> ${(blob.size/1024).toFixed(1)}KB (省 ${ratio}%)`);
        } catch (err) { logs.push(`[失败] ${file.name}: ${err.message}`); }
        finally { URL.revokeObjectURL(srcUrl); }
      }
      outEl.textContent = logs.join('\n');
      } finally { _btn.disabled = false; }
    });

    // === 图片防盗水印 ===
    let wmImgObj = null;
    let wmFileName = 'watermarked.png';
    function renderWatermark() {
      const status = document.getElementById('wmStatus');
      const canvas = document.getElementById('wmCanvas');
      if (!wmImgObj) { status.textContent = '请先选择一张图片。'; return; }
      const text = document.getElementById('wmText').value.trim() || '仅供专用';
      const alpha = Math.min(0.9, Math.max(0.05, Number(document.getElementById('wmAlpha').value) / 100));
      const size = Math.min(96, Math.max(12, Number(document.getElementById('wmSize').value) || 28));
      const angle = (Number(document.getElementById('wmAngle').value) || -30) * Math.PI / 180;
      canvas.width = wmImgObj.width;
      canvas.height = wmImgObj.height;
      const ctx = canvas.getContext('2d');
      ctx.drawImage(wmImgObj, 0, 0);
      ctx.save();
      ctx.font = `600 ${size}px sans-serif`;
      const rgb = document.getElementById('wmColor').value || '128,128,128';
      ctx.fillStyle = `rgba(${rgb}, ${alpha})`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      const stepX = Math.max(ctx.measureText(text).width + size * 3, 180);
      const stepY = Math.max(size * 4.5, 110);
      const diag = Math.hypot(canvas.width, canvas.height);
      ctx.translate(canvas.width / 2, canvas.height / 2);
      ctx.rotate(angle);
      for (let y = -diag; y <= diag; y += stepY) {
        for (let x = -diag; x <= diag; x += stepX) {
          ctx.fillText(text, x, y);
        }
      }
      ctx.restore();
      canvas.style.display = 'block';
      status.textContent = `预览就绪 (${canvas.width}x${canvas.height})，可点击“下载水印图”。`;
    }
    function loadWatermarkFile(f) {
      if (!f) return;
      wmFileName = f.name.replace(/\.[^.]+$/, '') + '-wm.png';
      const u = URL.createObjectURL(f);
      const img = new Image();
      img.onload = () => { wmImgObj = img; URL.revokeObjectURL(u); renderWatermark(); };
      img.onerror = () => { URL.revokeObjectURL(u); document.getElementById('wmStatus').textContent = '图片解码失败。'; };
      img.src = u;
    }
    document.getElementById('wmInput').addEventListener('change', (e) => {
      const f = e.target.files[0];
      e.target.value = '';
      loadWatermarkFile(f);
    });
    document.getElementById('wmRenderBtn').addEventListener('click', renderWatermark);
    ['wmText', 'wmAlpha', 'wmSize', 'wmAngle', 'wmColor'].forEach(id => {
      const el = document.getElementById(id);
      el.addEventListener('input', () => { if (wmImgObj) renderWatermark(); });
      el.addEventListener('change', () => { if (wmImgObj) renderWatermark(); });
    });
    document.getElementById('wmDownloadBtn').addEventListener('click', () => {
      const canvas = document.getElementById('wmCanvas');
      if (!wmImgObj) return;
      canvas.toBlob(b => b ? downloadBlob(b, wmFileName) : (document.getElementById('wmStatus').textContent = '导出失败：图片尺寸过大'), 'image/png');
    });

    // === PDF 懒加载与合并/拆分/旋转删页 ===
    let pdfLibLoadingPromise = null;
    async function ensurePdfLib(statusEl) {
      if (window.PDFLib) return;
      if (pdfLibLoadingPromise) return pdfLibLoadingPromise;
      pdfLibLoadingPromise = (async () => {
        const sources = [
          './vendor/pdf-lib.min.js',
          'https://cdn.jsdelivr.net/npm/pdf-lib@1.17.1/dist/pdf-lib.min.js',
          'https://unpkg.com/pdf-lib@1.17.1/dist/pdf-lib.min.js',
        ];
        for (const src of sources) {
          try {
            if (statusEl) statusEl.textContent = src.startsWith('./') ? '检查本地 pdf-lib...' : '正在按需加载 pdf-lib...';
            await new Promise((res, rej) => {
              const s = document.createElement('script');
              s.src = src;
              s.onload = res;
              s.onerror = () => { s.remove(); rej(new Error('load failed')); };
              document.head.appendChild(s);
            });
            if (window.PDFLib) return;
          } catch {}
        }
        throw new Error('加载 pdf-lib 失败（断网请运行 python pipeline/fetch_vendor.py）');
      })().finally(() => { pdfLibLoadingPromise = null; });
      return pdfLibLoadingPromise;
    }
    function parsePageRange(expr, maxPage) {
      const indices = [];
      for (const part of (expr || '').split(',')) {
        const p = part.trim();
        if (!p) continue;
        if (p.includes('-')) {
          const [a, b] = p.split('-').map(n => parseInt(n.trim(), 10));
          if (!isNaN(a) && !isNaN(b) && a <= b) {
            for (let i = Math.max(1, a); i <= Math.min(maxPage, b); i++) indices.push(i - 1);
          }
        } else {
          const n = parseInt(p, 10);
          if (!isNaN(n) && n >= 1 && n <= maxPage) indices.push(n - 1);
        }
      }
      return [...new Set(indices)];
    }

    let pdfQueue = [];
    function renderPdfQueue() {
      document.getElementById('pdfFileList').innerHTML = pdfQueue.map((f, idx) => `
        <div class="file-row mono">
          <span>${idx + 1}. ${esc(f.name)} (${(f.size/1024).toFixed(1)} KB)</span>
          <div class="meta-left">
            <button class="btn" data-pdfop="up" data-idx="${idx}">上移</button>
            <button class="btn" data-pdfop="down" data-idx="${idx}">下移</button>
            <button class="btn" data-pdfop="del" data-idx="${idx}">移除</button>
          </div>
        </div>
      `).join('');
    }
    document.getElementById('pdfMergeInput').addEventListener('change', (e) => { pdfQueue = pdfQueue.concat(Array.from(e.target.files)); e.target.value = ''; renderPdfQueue(); });
    document.getElementById('pdfClearBtn').addEventListener('click', () => { pdfQueue = []; renderPdfQueue(); });
    document.getElementById('pdfFileList').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-pdfop]');
      if (!btn) return;
      const idx = Number(btn.dataset.idx), op = btn.dataset.pdfop;
      if (op === 'up' && idx > 0) [pdfQueue[idx - 1], pdfQueue[idx]] = [pdfQueue[idx], pdfQueue[idx - 1]];
      else if (op === 'down' && idx < pdfQueue.length - 1) [pdfQueue[idx + 1], pdfQueue[idx]] = [pdfQueue[idx], pdfQueue[idx + 1]];
      else if (op === 'del') pdfQueue.splice(idx, 1);
      renderPdfQueue();
    });
    document.getElementById('pdfMergeBtn').addEventListener('click', async (ev) => {
      const _btn = ev.currentTarget; if (_btn.disabled) return; _btn.disabled = true;
      try {
      const status = document.getElementById('pdfStatus');
      if (pdfQueue.length < 2) { status.textContent = '请至少添加 2 个 PDF 文件。'; return; }
      try {
        await ensurePdfLib(status);
        status.textContent = '正在本地合并...';
        const merged = await PDFLib.PDFDocument.create();
        for (const f of pdfQueue) {
          const doc = await PDFLib.PDFDocument.load(await f.arrayBuffer());
          const pages = await merged.copyPages(doc, doc.getPageIndices());
          pages.forEach(p => merged.addPage(p));
        }
        const bytes = await merged.save();
        downloadBlob(new Blob([bytes], { type: 'application/pdf' }), 'merged.pdf');
        status.textContent = `合并完成：${pdfQueue.length} 个文件，${(bytes.length/1024).toFixed(1)} KB`;
      } catch (e) { status.textContent = '合并失败: ' + e.message; }
      } finally { _btn.disabled = false; }
    });
    document.getElementById('pdfSplitBtn').addEventListener('click', async (ev) => {
      const _btn = ev.currentTarget; if (_btn.disabled) return; _btn.disabled = true;
      try {
      const status = document.getElementById('pdfSplitStatus');
      const file = document.getElementById('pdfSplitInput').files[0];
      const expr = document.getElementById('pdfPageRange').value.trim();
      if (!file || !expr) { status.textContent = '请选择 PDF 文件并填写页码范围。'; return; }
      try {
        await ensurePdfLib(status);
        const srcDoc = await PDFLib.PDFDocument.load(await file.arrayBuffer());
        const total = srcDoc.getPageCount();
        const indices = parsePageRange(expr, total);
        if (!indices.length) { status.textContent = `页码无效（原文档共 ${total} 页）。`; return; }
        const outDoc = await PDFLib.PDFDocument.create();
        (await outDoc.copyPages(srcDoc, indices)).forEach(p => outDoc.addPage(p));
        const bytes = await outDoc.save();
        downloadBlob(new Blob([bytes], { type: 'application/pdf' }), file.name.replace(/\.pdf$/i, '') + '-extracted.pdf');
        status.textContent = `提取完成：${indices.length} / ${total} 页，${(bytes.length/1024).toFixed(1)} KB`;
      } catch (e) { status.textContent = '提取失败: ' + e.message; }
      } finally { _btn.disabled = false; }
    });
    document.getElementById('pdfEditBtn').addEventListener('click', async (ev) => {
      const _btn = ev.currentTarget; if (_btn.disabled) return; _btn.disabled = true;
      try {
      const status = document.getElementById('pdfEditStatus');
      const file = document.getElementById('pdfEditInput').files[0];
      if (!file) { status.textContent = '请先选择 PDF 文件。'; return; }
      try {
        await ensurePdfLib(status);
        const srcDoc = await PDFLib.PDFDocument.load(await file.arrayBuffer());
        const total = srcDoc.getPageCount();
        const delSet = new Set(parsePageRange(document.getElementById('pdfDeleteRange').value.trim(), total));
        const keepIdx = Array.from({ length: total }, (_, i) => i).filter(i => !delSet.has(i));
        if (!keepIdx.length) { status.textContent = '不能删除全部页面。'; return; }
        const deg = Number(document.getElementById('pdfRotateDeg').value) || 0;
        const outDoc = await PDFLib.PDFDocument.create();
        const pages = await outDoc.copyPages(srcDoc, keepIdx);
        pages.forEach(p => {
          if (deg !== 0) p.setRotation(PDFLib.degrees((p.getRotation().angle + deg) % 360));
          outDoc.addPage(p);
        });
        const bytes = await outDoc.save();
        downloadBlob(new Blob([bytes], { type: 'application/pdf' }), file.name.replace(/\.pdf$/i, '') + '-edited.pdf');
        status.textContent = `处理完成：保留 ${keepIdx.length}/${total} 页，旋转 ${deg}°，${(bytes.length/1024).toFixed(1)} KB`;
      } catch (e) { status.textContent = '处理失败: ' + e.message; }
      } finally { _btn.disabled = false; }
    });

    // === 文本工具 + CSV↔JSON ===
    function csvToJson(csv) {
      csv = String(csv || '').replace(/^\uFEFF/, '');
      const rows = [];
      let cur = [], field = '', inQ = false;
      for (let i = 0; i < csv.length; i++) {
        const ch = csv[i];
        if (inQ) {
          if (ch === '"' && csv[i + 1] === '"') { field += '"'; i++; }
          else if (ch === '"') inQ = false;
          else field += ch;
        } else {
          if (ch === '"') inQ = true;
          else if (ch === ',') { cur.push(field); field = ''; }
          else if (ch === '\n' || ch === '\r') {
            if (ch === '\r' && csv[i + 1] === '\n') i++;
            cur.push(field); field = '';
            if (cur.some(x => x !== '')) rows.push(cur);
            cur = [];
          } else field += ch;
        }
      }
      if (field !== '' || cur.length) { cur.push(field); rows.push(cur); }
      if (rows.length < 2) throw new Error('至少需要表头和 1 行数据');
      const headers = rows[0].map(h => h.trim());
      return JSON.stringify(rows.slice(1).map(r => Object.fromEntries(headers.map((h, i) => [h, r[i] ?? '']))), null, 2);
    }
    function jsonToCsv(txt) {
      const arr = JSON.parse(txt);
      if (!Array.isArray(arr) || !arr.length) throw new Error('请输入非空 JSON 对象数组');
      const keys = [...new Set(arr.flatMap(o => (o && typeof o === 'object') ? Object.keys(o) : []))];
      const cell = v => {
        const s = v == null ? '' : (typeof v === 'object' ? JSON.stringify(v) : String(v));
        return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
      };
      return [keys.map(cell).join(','), ...arr.map(o => keys.map(k => cell(o?.[k])).join(','))].join('\n');
    }

    document.getElementById('view-text').addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-textop]');
      if (!btn) return;
      const op = btn.dataset.textop;
      const val = document.getElementById('textIn').value;
      const out = document.getElementById('textOut');
      try {
        if (op === 'json_fmt') out.value = JSON.stringify(JSON.parse(val), null, 2);
        else if (op === 'json_min') out.value = JSON.stringify(JSON.parse(val));
        else if (op === 'csv2json') out.value = csvToJson(val);
        else if (op === 'json2csv') out.value = jsonToCsv(val);
        else if (op === 'b64_enc') out.value = utf8ToBase64(val);
        else if (op === 'b64_dec') out.value = base64ToUtf8(val);
        else if (op === 'url_enc') out.value = encodeURIComponent(val);
        else if (op === 'url_dec') out.value = decodeURIComponent(val);
        else if (op === 'dedup') out.value = [...new Set(val.split(/\r?\n/).map(s => s.trim()).filter(Boolean))].join('\n');
        else if (op === 'ts') {
          const t = val.trim();
          if (!t) out.value = `当前秒级: ${Math.floor(Date.now()/1000)}\n当前毫秒: ${Date.now()}\nISO: ${new Date().toISOString()}`;
          else if (/^\d{10,13}$/.test(t)) {
            const ms = t.length === 10 ? Number(t) * 1000 : Number(t);
            out.value = `本地时间: ${new Date(ms).toLocaleString()}\nUTC: ${new Date(ms).toISOString()}`;
          } else {
            const ms = Date.parse(t);
            out.value = isNaN(ms) ? '无法解析时间格式' : `秒级: ${Math.floor(ms/1000)}\n毫秒: ${ms}`;
          }
        } else if (op === 'stats') {
          const lines = val ? val.split(/\r?\n/).length : 0;
          out.value = `总字符: ${val.length} | 去空白字符: ${val.replace(/\s/g, '').length} | 行数: ${lines}`;
        } else if (op === 'sha256') {
          out.value = await sha256Hex(val);
        }
      } catch (err) { out.value = '错误: ' + err.message; }
    });
    document.getElementById('swapTextBtn').addEventListener('click', () => {
      const a = document.getElementById('textIn'), b = document.getElementById('textOut');
      [a.value, b.value] = [b.value, a.value];
    });
    document.getElementById('copyTextBtn').addEventListener('click', async (e) => {
      const ok = await copyTextSafe(document.getElementById('textOut').value);
      e.target.textContent = ok ? '已复制' : '失败';
      setTimeout(() => { e.target.textContent = '复制输出'; }, 1200);
    });

    // === 纯 JS 离线二维码生成器（ISO 18004, Byte UTF-8, ECC-M, V1..V10，已通过真机/OpenCV 解码验证） ===
    const QR_M = [
      null,
      [1,26,10,1,16,0,0],[2,44,16,1,28,0,0],[3,70,26,1,44,0,0],[4,100,18,2,32,0,0],[5,134,24,2,43,0,0],
      [6,172,16,4,27,0,0],[7,196,18,4,31,0,0],[8,242,22,2,38,2,39],[9,292,22,3,36,2,37],[10,346,26,4,43,1,44]
    ];
    const QR_ALIGN = [[],[],[6,18],[6,22],[6,26],[6,30],[6,34],[6,22,38],[6,24,42],[6,26,46],[6,28,50]];
    const QR_EXP = new Uint8Array(512), QR_LOG = new Uint8Array(256);
    { let x = 1; for (let i = 0; i < 255; i++) { QR_EXP[i] = x; QR_LOG[x] = i; x <<= 1; if (x & 0x100) x ^= 0x11d; } for (let i = 255; i < 512; i++) QR_EXP[i] = QR_EXP[i - 255]; }
    const qrMul = (a, b) => (a && b) ? QR_EXP[QR_LOG[a] + QR_LOG[b]] : 0;
    function qrRsEncode(data, ecLen) {
      let poly = [1];
      for (let i = 0; i < ecLen; i++) {
        const nxt = new Array(poly.length + 1).fill(0);
        for (let j = 0; j < poly.length; j++) { nxt[j] ^= poly[j]; nxt[j + 1] ^= qrMul(poly[j], QR_EXP[i]); }
        poly = nxt;
      }
      const rem = [...data, ...new Array(ecLen).fill(0)];
      for (let i = 0; i < data.length; i++) {
        const c = rem[i];
        if (c) for (let j = 1; j < poly.length; j++) rem[i + j] ^= qrMul(poly[j], c);
      }
      return rem.slice(data.length);
    }
    function qrEncodeMatrix(text) {
      const dataBytes = Array.from(new TextEncoder().encode(text));
      let ver = 0;
      for (let v = 1; v <= 10; v++) {
        const [, , , g1b, g1d, g2b, g2d] = QR_M[v];
        const cap = g1b * g1d + g2b * g2d;
        const hdr = 4 + (v < 10 ? 8 : 16);
        if (hdr + dataBytes.length * 8 <= cap * 8) { ver = v; break; }
      }
      if (!ver) throw new Error('文本过长（纯离线二维码上限约 210 UTF-8 字节）');
      const [, , ecLen, g1b, g1d, g2b, g2d] = QR_M[ver];
      const dataCap = g1b * g1d + g2b * g2d;
      const bits = [];
      const push = (val, n) => { for (let i = n - 1; i >= 0; i--) bits.push((val >> i) & 1); };
      push(4, 4); push(dataBytes.length, ver < 10 ? 8 : 16);
      dataBytes.forEach(b => push(b, 8));
      push(0, Math.min(4, dataCap * 8 - bits.length));
      while (bits.length % 8) bits.push(0);
      const cw = [];
      for (let i = 0; i < bits.length; i += 8) {
        let b = 0; for (let j = 0; j < 8; j++) b = (b << 1) | bits[i + j]; cw.push(b);
      }
      for (let pi = 0; cw.length < dataCap; pi++) cw.push(pi & 1 ? 0x11 : 0xec);
      const bData = [], bEc = []; let off = 0;
      for (let i = 0; i < g1b; i++) { const blk = cw.slice(off, off + g1d); off += g1d; bData.push(blk); bEc.push(qrRsEncode(blk, ecLen)); }
      for (let i = 0; i < g2b; i++) { const blk = cw.slice(off, off + g2d); off += g2d; bData.push(blk); bEc.push(qrRsEncode(blk, ecLen)); }
      const finalCw = [];
      for (let i = 0; i < Math.max(g1d, g2d); i++) bData.forEach(b => { if (i < b.length) finalCw.push(b[i]); });
      for (let i = 0; i < ecLen; i++) bEc.forEach(e => finalCw.push(e[i]));

      const size = ver * 4 + 17;
      const mat = Array.from({ length: size }, () => new Uint8Array(size));
      const fn = Array.from({ length: size }, () => new Uint8Array(size));
      const setFn = (r, c, v) => { if (r >= 0 && r < size && c >= 0 && c < size) { mat[r][c] = v ? 1 : 0; fn[r][c] = 1; } };
      [[0,0],[0,size-7],[size-7,0]].forEach(([fr, fc]) => {
        for (let dr = -1; dr <= 7; dr++) for (let dc = -1; dc <= 7; dc++) {
          const inO = dr >= 0 && dr <= 6 && dc >= 0 && dc <= 6;
          const onB = dr === 0 || dr === 6 || dc === 0 || dc === 6;
          const inC = dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4;
          setFn(fr + dr, fc + dc, inO && (onB || inC));
        }
      });
      for (let i = 8; i < size - 8; i++) { setFn(6, i, i % 2 === 0); setFn(i, 6, i % 2 === 0); }
      QR_ALIGN[ver].forEach(r0 => QR_ALIGN[ver].forEach(c0 => {
        if ((r0 === 6 && c0 === 6) || (r0 === 6 && c0 === size - 7) || (r0 === size - 7 && c0 === 6)) return;
        for (let dr = -2; dr <= 2; dr++) for (let dc = -2; dc <= 2; dc++) setFn(r0 + dr, c0 + dc, Math.max(Math.abs(dr), Math.abs(dc)) !== 1);
      }));
      for (let i = 0; i < 9; i++) { if (!fn[8][i]) setFn(8, i, 0); if (!fn[i][8]) setFn(i, 8, 0); }
      for (let i = 0; i < 8; i++) { setFn(8, size - 1 - i, 0); setFn(size - 1 - i, 8, 0); }
      setFn(size - 8, 8, 1);
      if (ver >= 7) {
        let d = ver << 12;
        for (let i = 5; i >= 0; i--) if ((d >> (i + 12)) & 1) d ^= 0x1f25 << i;
        const vb = (ver << 12) | d;
        for (let i = 0; i < 18; i++) {
          const bit = (vb >> i) & 1, a = size - 11 + (i % 3), b = Math.floor(i / 3);
          setFn(a, b, bit); setFn(b, a, bit);
        }
      }
      const dBits = [];
      finalCw.forEach(b => { for (let i = 7; i >= 0; i--) dBits.push((b >> i) & 1); });
      let bi = 0, up = true;
      for (let col = size - 1; col > 0; col -= 2) {
        if (col === 6) col--;
        for (let i = 0; i < size; i++) {
          const r = up ? (size - 1 - i) : i;
          for (const dc of [0, -1]) {
            const c = col + dc;
            if (!fn[r][c]) mat[r][c] = bi < dBits.length ? dBits[bi++] : 0;
          }
        }
        up = !up;
      }
      const maskFn = (m, r, c) => [
        (r + c) % 2 === 0, r % 2 === 0, c % 3 === 0, (r + c) % 3 === 0,
        (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0,
        ((r * c) % 2) + ((r * c) % 3) === 0,
        (((r * c) % 2) + ((r * c) % 3)) % 2 === 0,
        (((r + c) % 2) + ((r * c) % 3)) % 2 === 0
      ][m];
      let best = null, bestPen = 1e9;
      for (let m = 0; m < 8; m++) {
        const out = mat.map(row => new Uint8Array(row));
        for (let r = 0; r < size; r++) for (let c = 0; c < size; c++) if (!fn[r][c] && maskFn(m, r, c)) out[r][c] ^= 1;
        let d = m << 10;
        for (let i = 4; i >= 0; i--) if ((d >> (i + 10)) & 1) d ^= 0x537 << i;
        const fb = ((m << 10) | d) ^ 0x5412;
        for (let i = 0; i < 6; i++) out[8][i] = (fb >> (14 - i)) & 1;
        out[8][7] = (fb >> 8) & 1; out[8][8] = (fb >> 7) & 1; out[7][8] = (fb >> 6) & 1;
        for (let i = 0; i < 6; i++) out[5 - i][8] = (fb >> (5 - i)) & 1;
        for (let i = 0; i < 7; i++) out[size - 1 - i][8] = (fb >> (14 - i)) & 1;
        for (let i = 0; i < 8; i++) out[8][size - 8 + i] = (fb >> (7 - i)) & 1;
        let dark = 0;
        for (let r = 0; r < size; r++) for (let c = 0; c < size; c++) dark += out[r][c];
        const pen = Math.abs(dark * 20 - size * size * 10);
        if (pen < bestPen) { bestPen = pen; best = out; }
      }
      return best;
    }

    function drawQrToCanvas(text, canvas) {
      const mat = qrEncodeMatrix(text);
      const n = mat.length, scale = 6, pad = 4;
      canvas.width = canvas.height = (n + pad * 2) * scale;
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = '#000000';
      for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) {
        if (mat[r][c]) ctx.fillRect((c + pad) * scale, (r + pad) * scale, scale, scale);
      }
      canvas.style.display = 'block';
      return n;
    }

    let qrReady = false;
    document.getElementById('qrGenBtn').addEventListener('click', () => {
      const txt = document.getElementById('qrText').value.trim();
      const st = document.getElementById('qrStatus');
      const canvas = document.getElementById('qrCanvas');
      if (!txt) { st.textContent = '请输入内容。'; return; }
      try {
        const n = drawQrToCanvas(txt, canvas);
        qrReady = true;
        st.textContent = `已生成 (${n}x${n} 模块，ECC-M)`;
      } catch (e) { qrReady = false; st.textContent = '生成失败: ' + e.message; }
    });
    document.getElementById('qrDownBtn').addEventListener('click', () => {
      if (!qrReady) { document.getElementById('qrStatus').textContent = '请先点击“生成二维码”。'; return; }
      document.getElementById('qrCanvas').toBlob(b => b ? downloadBlob(b, 'localbox-qr.png') : (document.getElementById('qrStatus').textContent = '导出失败'), 'image/png');
    });
    document.getElementById('lanQrBtn').addEventListener('click', async (ev) => {
      const btn = ev.currentTarget;
      const baseUrl = document.getElementById('lanUrlSelect').value;
      const hint = document.getElementById('lanQrHint');
      if (!baseUrl) return;
      btn.disabled = true;
      let targetUrl = baseUrl;
      let pairNote = '';
      try {
        if (serverInfo && serverInfo.lan_mode && ensurePinIfNeeded()) {
          const res = await fetch('./api/pair/issue', { method: 'POST', headers: apiHeaders('pair_issue') });
          const d = await res.json().catch(() => ({}));
          if (clearPinOn401(res)) {
            hint.textContent = d.message || 'PIN 已失效，请重新点击生成扫码链接。';
            return;
          }
          if (res.ok && d.ok && d.code) {
            targetUrl = `${baseUrl}/?pair=${encodeURIComponent(d.code)}`;
            pairNote = `（含 ${d.expires_in || 60} 秒单次免 PIN 配对码）`;
          }
        }
        drawQrToCanvas(targetUrl, document.getElementById('lanQrCanvas'));
        hint.textContent = `扫码直连: ${baseUrl} ${pairNote}`;
      } catch (e) { hint.textContent = '生成失败: ' + e.message; }
      finally { btn.disabled = false; }
    });

    // === 行级 Diff 对比 (优先 Web Worker 后台计算，不卡主线程) ===
    document.getElementById('diffRunBtn').addEventListener('click', async (ev) => {
      const btn = ev.currentTarget;
      const a = document.getElementById('diffA').value.split(/\r?\n/);
      const b = document.getElementById('diffB').value.split(/\r?\n/);
      const box = document.getElementById('diffOut');
      const st = document.getElementById('diffStats');
      if (a.length > 1200 || b.length > 1200) { st.textContent = '单侧超过 1200 行，请缩减后对比。'; return; }
      btn.disabled = true;
      st.textContent = '正在后台比对差异...';
      try {
        let res = null;
        try {
          res = await runBgWorker('diff', { a, b });
        } catch {
          const m = a.length, n = b.length;
          const dp = Array.from({ length: m + 1 }, () => new Uint16Array(n + 1));
          for (let i = m - 1; i >= 0; i--) {
            for (let j = n - 1; j >= 0; j--) {
              dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
            }
          }
          const ops = [];
          let i = 0, j = 0, added = 0, removed = 0;
          while (i < m && j < n) {
            if (a[i] === b[j]) { ops.push(['eq', a[i]]); i++; j++; }
            else if (dp[i + 1][j] >= dp[i][j + 1]) { ops.push(['del', a[i]]); i++; removed++; }
            else { ops.push(['add', b[j]]); j++; added++; }
          }
          while (i < m) { ops.push(['del', a[i++]]); removed++; }
          while (j < n) { ops.push(['add', b[j++]]); added++; }
          res = { ops, added, removed };
        }
        const out = res.ops.map(([k, line]) =>
          k === 'eq' ? `<span class="diff-eq">  ${esc(line)}</span>`
          : (k === 'del' ? `<span class="diff-del">- ${esc(line)}</span>` : `<span class="diff-add">+ ${esc(line)}</span>`)
        );
        st.textContent = `新增 ${res.added} 行 · 删除 ${res.removed} 行`;
        box.style.display = 'block';
        box.innerHTML = out.join('');
      } finally { btn.disabled = false; }
    });

    // === 正则实时测试 ===
    document.getElementById('rxRunBtn').addEventListener('click', () => {
      const pat = document.getElementById('rxPattern').value;
      const flags = document.getElementById('rxFlags').value.trim();
      const input = document.getElementById('rxInput').value;
      const out = document.getElementById('rxOut');
      if (!pat) { out.textContent = '请输入正则模式。'; return; }
      try {
        const re = new RegExp(pat, flags);
        const matches = [];
        let truncated = false;
        if (flags.includes('g')) {
          for (const m of input.matchAll(re)) {
            if (matches.length >= 500) { truncated = true; break; }
            matches.push(m);
          }
        } else {
          const m = input.match(re);
          if (m) matches.push(m);
        }
        if (!matches.length) { out.textContent = '0 处匹配。'; return; }
        const head = truncated ? '共 500+ 处匹配 (仅展示前 50 处):\n' : `共 ${matches.length} 处匹配:\n`;
        out.textContent = head + matches.slice(0, 50).map((m, idx) =>
          `#${idx + 1} [位置 ${m.index}]: ${m[0]}` + (m.length > 1 ? ` | 分组: ${JSON.stringify(m.slice(1))}` : '')
        ).join('\n');
      } catch (e) { out.textContent = '正则语法错误: ' + e.message; }
    });

    // === 密码与 UUID ===
    document.getElementById('genPwdBtn').addEventListener('click', () => {
      const len = Math.min(128, Math.max(8, Number(document.getElementById('pwdLen').value) || 20));
      let chars = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789';
      if (document.getElementById('pwdSym').checked) chars += '!@#$%^&*()-_=+[]{}';
      const arr = new Uint32Array(len);
      if (window.crypto && crypto.getRandomValues) crypto.getRandomValues(arr);
      else for (let i = 0; i < len; i++) arr[i] = Math.floor(Math.random() * 0xffffffff);
      document.getElementById('pwdOut').value = Array.from(arr, n => chars[n % chars.length]).join('');
    });
    document.getElementById('genUuidBtn').addEventListener('click', () => { document.getElementById('pwdOut').value = generateUuidV4(); });
    document.getElementById('copyPwdBtn').addEventListener('click', async (e) => {
      const ok = await copyTextSafe(document.getElementById('pwdOut').value);
      e.target.textContent = ok ? '已复制' : '失败';
      setTimeout(() => { e.target.textContent = '复制'; }, 1200);
    });

    // === 备份与导入 ===
    document.getElementById('exportCfgBtn').addEventListener('click', () => {
      downloadBlob(new Blob([JSON.stringify(state, null, 2)], { type: 'application/json' }), 'localbox-backup.json');
      document.getElementById('cfgStatus').textContent = '已导出 localbox-backup.json';
    });
    document.getElementById('importCfgInput').addEventListener('change', async (e) => {
      const file = e.target.files[0];
      e.target.value = '';
      if (!file) return;
      try {
        const imported = JSON.parse(await file.text());
        if (!imported || typeof imported !== 'object') throw new Error('格式无效');
        state = sanitizeState(imported);
        saveState();
        document.documentElement.dataset.theme = state.theme;
        renderIntel();
        document.getElementById('cfgStatus').textContent = '导入成功，状态已恢复。';
      } catch (err) { document.getElementById('cfgStatus').textContent = '导入失败: ' + err.message; }
    });
    document.getElementById('setPinBtn').addEventListener('click', () => {
      const input = window.prompt('请输入电脑终端显示的 8 位数字 PIN（留空清除）:', cachedPin);
      if (input === null) return;
      const clean = input.trim();
      if (clean && !/^\d{8}$/.test(clean)) {
        document.getElementById('cfgStatus').textContent = 'PIN 必须是 8 位纯数字，未保存。';
        return;
      }
      cachedPin = clean;
      if (cachedPin) sessionStorage.setItem('localbox_lan_pin', cachedPin);
      else sessionStorage.removeItem('localbox_lan_pin');
      document.getElementById('cfgStatus').textContent = cachedPin ? '已更新局域网 PIN。' : '已清除本地 PIN 缓存。';
      if (cachedPin) startSseStream(); else stopSseStream();
    });
    document.getElementById('clearStateBtn').addEventListener('click', () => {
      state.read = []; saveState(); renderIntel();
      document.getElementById('cfgStatus').textContent = '已清空已读记录。';
    });


    // === 本地文档索引刷新 ===
    document.getElementById('reindexDocsBtn').addEventListener('click', async (e) => {
      if (!serverInfo || !ensurePinIfNeeded()) return;
      const btn = e.target;
      const st = document.getElementById('searchStatus');
      btn.disabled = true;
      st.textContent = '正在增量扫描本地文档目录...';
      try {
        const res = await fetch('./api/docs/reindex', { method: 'POST', headers: apiHeaders('reindex') });
        const d = await res.json().catch(() => ({}));
        if (clearPinOn401(res)) { st.textContent = d.message || 'PIN 错误'; return; }
        if (!res.ok || !d.ok) throw new Error(d.message || res.status);
        st.textContent = `文档索引已更新：共 ${d.total} 份（新增 ${d.added} / 更新 ${d.updated} / 跳过 ${d.skipped}，FTS5: ${d.fts5 ? '开启' : '降级'}）`;
      } catch (err) { st.textContent = '刷新失败: ' + err.message; }
      finally { btn.disabled = false; }
    });

    // === 图片可视化裁剪 / 旋转 / 翻转 ===
    let cropBaseCanvas = null;
    let cropFileName = 'cropped.png';
    let cropRect = null;
    let cropDragging = false;
    let cropStart = null;
    const cropCanvas = document.getElementById('cropCanvas');

    function redrawCropView() {
      if (!cropBaseCanvas) return;
      cropCanvas.width = cropBaseCanvas.width;
      cropCanvas.height = cropBaseCanvas.height;
      const ctx = cropCanvas.getContext('2d');
      ctx.drawImage(cropBaseCanvas, 0, 0);
      if (cropRect && cropRect.w > 4 && cropRect.h > 4) {
        ctx.fillStyle = 'rgba(0,0,0,0.45)';
        ctx.fillRect(0, 0, cropCanvas.width, cropRect.y);
        ctx.fillRect(0, cropRect.y + cropRect.h, cropCanvas.width, cropCanvas.height - cropRect.y - cropRect.h);
        ctx.fillRect(0, cropRect.y, cropRect.x, cropRect.h);
        ctx.fillRect(cropRect.x + cropRect.w, cropRect.y, cropCanvas.width - cropRect.x - cropRect.w, cropRect.h);
        ctx.strokeStyle = '#3b82f6';
        ctx.lineWidth = Math.max(2, Math.round(cropCanvas.width / 300));
        ctx.strokeRect(cropRect.x, cropRect.y, cropRect.w, cropRect.h);
      }
      cropCanvas.style.display = 'block';
    }
    function transformCropBase(mode) {
      if (!cropBaseCanvas) return;
      const src = cropBaseCanvas;
      const dst = document.createElement('canvas');
      const dctx = dst.getContext('2d');
      if (mode === 'rotL' || mode === 'rotR') {
        dst.width = src.height; dst.height = src.width;
        dctx.translate(dst.width / 2, dst.height / 2);
        dctx.rotate((mode === 'rotR' ? 90 : -90) * Math.PI / 180);
        dctx.drawImage(src, -src.width / 2, -src.height / 2);
      } else {
        dst.width = src.width; dst.height = src.height;
        dctx.translate(mode === 'flipH' ? dst.width : 0, mode === 'flipV' ? dst.height : 0);
        dctx.scale(mode === 'flipH' ? -1 : 1, mode === 'flipV' ? -1 : 1);
        dctx.drawImage(src, 0, 0);
      }
      cropBaseCanvas = dst;
      cropRect = null;
      redrawCropView();
      document.getElementById('cropStatus').textContent = `当前画布尺寸: ${dst.width} x ${dst.height}`;
    }
    function canvasCoords(ev) {
      const box = cropCanvas.getBoundingClientRect();
      const sx = cropCanvas.width / Math.max(1, box.width);
      const sy = cropCanvas.height / Math.max(1, box.height);
      return {
        x: Math.max(0, Math.min(cropCanvas.width, (ev.clientX - box.left) * sx)),
        y: Math.max(0, Math.min(cropCanvas.height, (ev.clientY - box.top) * sy)),
      };
    }
    function loadCropFile(f) {
      if (!f) return;
      cropFileName = f.name.replace(/\.[^.]+$/, '') + '-crop.png';
      const u = URL.createObjectURL(f);
      const img = new Image();
      img.onload = () => {
        const c = document.createElement('canvas');
        c.width = img.width; c.height = img.height;
        c.getContext('2d').drawImage(img, 0, 0);
        cropBaseCanvas = c;
        cropRect = null;
        URL.revokeObjectURL(u);
        redrawCropView();
        document.getElementById('cropStatus').textContent = `已加载 ${img.width} x ${img.height}，拖动框选或直接旋转/翻转。`;
      };
      img.onerror = () => { URL.revokeObjectURL(u); document.getElementById('cropStatus').textContent = '图片加载失败。'; };
      img.src = u;
    }
    document.getElementById('cropInput').addEventListener('change', (e) => {
      const f = e.target.files[0];
      e.target.value = '';
      loadCropFile(f);
    });
    cropCanvas.addEventListener('pointerdown', (e) => {
      if (!cropBaseCanvas) return;
      cropDragging = true;
      cropStart = canvasCoords(e);
      cropRect = { x: cropStart.x, y: cropStart.y, w: 0, h: 0 };
      cropCanvas.setPointerCapture(e.pointerId);
    });
    cropCanvas.addEventListener('pointermove', (e) => {
      if (!cropDragging || !cropStart) return;
      const cur = canvasCoords(e);
      cropRect = {
        x: Math.round(Math.min(cropStart.x, cur.x)),
        y: Math.round(Math.min(cropStart.y, cur.y)),
        w: Math.round(Math.abs(cur.x - cropStart.x)),
        h: Math.round(Math.abs(cur.y - cropStart.y)),
      };
      redrawCropView();
    });
    cropCanvas.addEventListener('pointerup', () => {
      cropDragging = false;
      if (cropRect && cropRect.w > 4 && cropRect.h > 4) {
        document.getElementById('cropStatus').textContent = `已选区域: ${cropRect.w} x ${cropRect.h} (起点 ${cropRect.x},${cropRect.y})`;
      }
    });
    cropCanvas.addEventListener('pointercancel', () => { cropDragging = false; });
    document.getElementById('cropRotLBtn').addEventListener('click', () => transformCropBase('rotL'));
    document.getElementById('cropRotRBtn').addEventListener('click', () => transformCropBase('rotR'));
    document.getElementById('cropFlipHBtn').addEventListener('click', () => transformCropBase('flipH'));
    document.getElementById('cropFlipVBtn').addEventListener('click', () => transformCropBase('flipV'));
    document.getElementById('cropResetBtn').addEventListener('click', () => { cropRect = null; redrawCropView(); });
    document.getElementById('cropExportBtn').addEventListener('click', () => {
      if (!cropBaseCanvas) { document.getElementById('cropStatus').textContent = '请先选择图片。'; return; }
      const r = (cropRect && cropRect.w > 4 && cropRect.h > 4)
        ? {
            x: Math.max(0, Math.min(cropBaseCanvas.width - 1, cropRect.x)),
            y: Math.max(0, Math.min(cropBaseCanvas.height - 1, cropRect.y)),
            w: Math.max(1, Math.min(cropRect.w, cropBaseCanvas.width - Math.max(0, cropRect.x))),
            h: Math.max(1, Math.min(cropRect.h, cropBaseCanvas.height - Math.max(0, cropRect.y))),
          }
        : { x: 0, y: 0, w: cropBaseCanvas.width, h: cropBaseCanvas.height };
      const out = document.createElement('canvas');
      out.width = r.w; out.height = r.h;
      out.getContext('2d').drawImage(cropBaseCanvas, r.x, r.y, r.w, r.h, 0, 0, r.w, r.h);
      out.toBlob(b => {
        if (b) {
          downloadBlob(b, cropFileName);
          document.getElementById('cropStatus').textContent = `已导出 ${r.w} x ${r.h} 无 EXIF 图片。`;
        } else {
          document.getElementById('cropStatus').textContent = '导出失败：画布尺寸超出限制';
        }
      }, 'image/png');
    });

    // === 本地离线 OCR 截图取字（含 Ctrl+V 直接粘贴截图） ===
    let ocrPendingBlob = null;
    let ocrBusy = false;
    let androidOcrResolver = null;
    window.__onAndroidOcrResult = function(payload) {
      if (typeof androidOcrResolver === 'function') {
        const fn = androidOcrResolver;
        androidOcrResolver = null;
        fn(payload);
      }
    };

    async function executeOcr(blob) {
      const st = document.getElementById('ocrStatus');
      const out = document.getElementById('ocrOut');
      const btn = document.getElementById('ocrRunBtn');
      if (ocrBusy) { st.textContent = '上一张图片仍在识别中，请稍候...'; return; }
      if (!blob) { st.textContent = '请先选择图片或按 Ctrl+V 粘贴截图。'; return; }
      if (blob.size > 15 * 1024 * 1024) { st.textContent = '单张 OCR 图片上限 15MB。'; return; }

      // 安卓 APK 端侧离线 ML Kit OCR（完全断网、不依赖电脑）
      if (window.LocalBoxAndroid && typeof window.LocalBoxAndroid.beginOcr === 'function') {
        ocrBusy = true;
        btn.disabled = true;
        st.textContent = '正在调用安卓端侧离线 ML Kit 识别...';
        let ocrId = '';
        let timer = null;
        try {
          ocrId = window.LocalBoxAndroid.beginOcr();
          if (!ocrId) throw new Error('无法初始化端侧 OCR 缓冲区');
          const bytes = new Uint8Array(await blob.arrayBuffer());
          const CHUNK = 48 * 1024;
          for (let off = 0; off < bytes.length; off += CHUNK) {
            const slice = bytes.subarray(off, Math.min(bytes.length, off + CHUNK));
            let bin = '';
            for (let i = 0; i < slice.length; i++) bin += String.fromCharCode(slice[i]);
            if (!window.LocalBoxAndroid.writeOcrChunk(ocrId, btoa(bin))) {
              throw new Error('传输图片至端侧 OCR 失败');
            }
          }
          const result = await new Promise((resolve, reject) => {
            androidOcrResolver = resolve;
            timer = setTimeout(() => {
              androidOcrResolver = null;
              reject(new Error('端侧 OCR 识别超时'));
            }, 35000);
            if (!window.LocalBoxAndroid.runOcr(ocrId)) {
              clearTimeout(timer);
              androidOcrResolver = null;
              reject(new Error('启动端侧 OCR 失败'));
            }
            ocrId = '';
          });
          if (!result || !result.ok) throw new Error((result && result.error) || '识别失败');
          out.value = result.text || '';
          st.textContent = `端侧离线识别完成：共 ${result.line_count || 0} 行，耗时 ${result.elapsed_ms || 0} ms`;
        } catch (err) {
          if (ocrId && typeof window.LocalBoxAndroid.abortOcr === 'function') {
            window.LocalBoxAndroid.abortOcr(ocrId);
          }
          st.textContent = '端侧 OCR 失败: ' + err.message;
        } finally {
          if (timer) clearTimeout(timer);
          androidOcrResolver = null;
          ocrBusy = false;
          btn.disabled = false;
        }
        return;
      }

      if (!serverInfo) { st.textContent = '离线 OCR 需在电脑运行 start.bat，或使用安卓独立 APK。'; return; }
      if (!ensurePinIfNeeded()) return;
      ocrBusy = true;
      btn.disabled = true;
      st.textContent = '正在本地 OCR 识别...';
      const ac = new AbortController();
      const ocrTimer = setTimeout(() => ac.abort(), 55000);
      try {
        const res = await fetch('./api/ocr', {
          method: 'POST',
          headers: { 'Content-Type': blob.type || 'application/octet-stream', ...apiHeaders('ocr') },
          body: blob,
          signal: ac.signal,
        });
        const d = await res.json().catch(() => ({}));
        if (clearPinOn401(res)) { st.textContent = d.message || 'PIN 错误'; return; }
        if (!res.ok || !d.ok) { st.textContent = d.message || `识别失败 (${res.status})`; return; }
        out.value = d.text || '';
        st.textContent = `识别完成：共 ${d.line_count} 行，耗时 ${d.elapsed_ms} ms`;
      } catch (err) { st.textContent = err.name === 'AbortError' ? 'OCR 识别超时，请检查图片体积或稍后重试。' : ('请求失败: ' + err.message); }
      finally { clearTimeout(ocrTimer); ocrBusy = false; btn.disabled = false; }
    }
    document.getElementById('ocrInput').addEventListener('change', (e) => {
      ocrPendingBlob = e.target.files[0] || null;
      if (ocrPendingBlob) document.getElementById('ocrStatus').textContent = `已载入 ${ocrPendingBlob.name}，点击“识别文字”。`;
    });
    document.getElementById('ocrRunBtn').addEventListener('click', () => executeOcr(ocrPendingBlob));
    document.getElementById('ocrCopyBtn').addEventListener('click', async (e) => {
      const ok = await copyTextSafe(document.getElementById('ocrOut').value);
      e.target.textContent = ok ? '已复制' : '失败';
      setTimeout(() => { e.target.textContent = '复制结果'; }, 1200);
    });
    window.addEventListener('paste', (e) => {
      if (!document.getElementById('view-img').classList.contains('active')) return;
      const item = Array.from(e.clipboardData?.items || []).find(i => i.type.startsWith('image/'));
      if (!item) return;
      ocrPendingBlob = item.getAsFile();
      if (ocrPendingBlob) executeOcr(ocrPendingBlob);
    });

    // === PDF 防盗水印、自动页码与清元数据 + N-up 多页合一 ===
    async function renderTextToPngBytes(text, fontSize, alpha, angleDeg) {
      const c = document.createElement('canvas');
      c.width = 480; c.height = 240;
      const ctx = c.getContext('2d');
      ctx.clearRect(0, 0, c.width, c.height);
      ctx.save();
      ctx.translate(c.width / 2, c.height / 2);
      ctx.rotate(angleDeg * Math.PI / 180);
      ctx.font = `600 ${fontSize}px sans-serif`;
      ctx.fillStyle = `rgba(128, 128, 128, ${alpha})`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(text, 0, 0);
      ctx.restore();
      const blob = await new Promise((res, rej) => c.toBlob(b => b ? res(b) : rej(new Error('水印渲染失败')), 'image/png'));
      return new Uint8Array(await blob.arrayBuffer());
    }

    document.getElementById('pdfWmBtn').addEventListener('click', async (ev) => {
      const _btn = ev.currentTarget; if (_btn.disabled) return; _btn.disabled = true;
      try {
      const st = document.getElementById('pdfWmStatus');
      const file = relayInputs.pdfWm || document.getElementById('pdfWmInput').files[0];
      if (!file) { st.textContent = '请先选择 PDF 文件。'; return; }
      try {
        await ensurePdfLib(st);
        st.textContent = '正在本地处理 PDF...';
        const doc = await PDFLib.PDFDocument.load(await file.arrayBuffer());
        const wmText = document.getElementById('pdfWmText').value.trim();
        const alpha = Math.min(0.8, Math.max(0.05, Number(document.getElementById('pdfWmAlpha').value) / 100));
        const addNum = document.getElementById('pdfAddPageNum').checked;
        const stripMeta = document.getElementById('pdfStripMeta').checked;
        if (!wmText && !addNum && !stripMeta) { st.textContent = '请至少启用水印、页码或清元数据中的一项。'; return; }

        let wmImg = null;
        if (wmText) {
          const pngBytes = await renderTextToPngBytes(wmText, 26, alpha, -28);
          wmImg = await doc.embedPng(pngBytes);
        }
        const font = addNum ? await doc.embedFont(PDFLib.StandardFonts.Helvetica) : null;
        const pages = doc.getPages();
        const total = pages.length;

        pages.forEach((page, idx) => {
          const { width, height } = page.getSize();
          if (wmImg) {
            const tileW = Math.min(260, width * 0.48);
            const tileH = tileW * 0.5;
            for (let y = 20; y < height; y += tileH * 1.45) {
              for (let x = 10; x < width; x += tileW * 1.15) {
                page.drawImage(wmImg, { x, y, width: tileW, height: tileH });
              }
            }
          }
          if (font) {
            const label = `${idx + 1} / ${total}`;
            const tw = font.widthOfTextAtSize(label, 10);
            page.drawText(label, { x: (width - tw) / 2, y: 16, size: 10, font, color: PDFLib.rgb(0.45, 0.45, 0.45) });
          }
        });

        if (stripMeta) {
          doc.setTitle(''); doc.setAuthor(''); doc.setSubject('');
          doc.setKeywords([]); doc.setProducer(''); doc.setCreator('');
        }
        const bytes = await doc.save();
        downloadBlob(new Blob([bytes], { type: 'application/pdf' }), file.name.replace(/\.pdf$/i, '') + '-protected.pdf');
        st.textContent = `处理完成：共 ${total} 页，${(bytes.length / 1024).toFixed(1)} KB`;
      } catch (e) { st.textContent = '处理失败: ' + e.message; }
      } finally { _btn.disabled = false; }
    });

    document.getElementById('pdfNupBtn').addEventListener('click', async (ev) => {
      const _btn = ev.currentTarget; if (_btn.disabled) return; _btn.disabled = true;
      try {
      const st = document.getElementById('pdfNupStatus');
      const file = document.getElementById('pdfNupInput').files[0];
      if (!file) { st.textContent = '请先选择 PDF 文件。'; return; }
      const nup = Number(document.getElementById('pdfNupMode').value) || 2;
      try {
        await ensurePdfLib(st);
        st.textContent = `正在生成 ${nup} 合 1 拼版...`;
        const srcDoc = await PDFLib.PDFDocument.load(await file.arrayBuffer());
        const outDoc = await PDFLib.PDFDocument.create();
        const srcPages = srcDoc.getPages();
        if (!srcPages.length) { st.textContent = '该 PDF 不包含可拼版页面。'; return; }
        const embedded = await outDoc.embedPages(srcPages);

        const pageW = nup === 2 ? 842 : 595; // A4 横向 / 纵向 (pt)
        const pageH = nup === 2 ? 595 : 842;
        const cols = 2, rows = nup === 2 ? 1 : 2;
        const margin = 18;
        const cellW = (pageW - margin * (cols + 1)) / cols;
        const cellH = (pageH - margin * (rows + 1)) / rows;

        for (let i = 0; i < embedded.length; i += nup) {
          const sheet = outDoc.addPage([pageW, pageH]);
          for (let k = 0; k < nup && (i + k) < embedded.length; k++) {
            const ep = embedded[i + k];
            const col = k % cols;
            const row = Math.floor(k / cols);
            const scale = Math.min(cellW / Math.max(1, ep.width), cellH / Math.max(1, ep.height));
            const dw = ep.width * scale;
            const dh = ep.height * scale;
            const x = margin + col * (cellW + margin) + (cellW - dw) / 2;
            const y = pageH - margin - (row + 1) * cellH - row * margin + (cellH - dh) / 2;
            sheet.drawPage(ep, { x, y, width: dw, height: dh });
          }
        }
        const bytes = await outDoc.save();
        downloadBlob(new Blob([bytes], { type: 'application/pdf' }), file.name.replace(/\.pdf$/i, '') + `-${nup}up.pdf`);
        st.textContent = `拼版完成：原 ${embedded.length} 页 -> ${outDoc.getPageCount()} 张 (${(bytes.length/1024).toFixed(1)} KB)`;
      } catch (e) { st.textContent = '拼版失败: ' + e.message; }
      } finally { _btn.disabled = false; }
    });

    // === 离线二维码识别（优先原生 BarcodeDetector，自动回退按需加载 jsQR） ===
    let jsQrLoadingPromise = null;
    async function ensureJsQr() {
      if (window.jsQR) return;
      if (jsQrLoadingPromise) return jsQrLoadingPromise;
      jsQrLoadingPromise = (async () => {
        const srcs = [
          './vendor/jsQR.js',
          'https://cdn.jsdelivr.net/npm/jsqr@1.4.0/dist/jsQR.js',
          'https://unpkg.com/jsqr@1.4.0/dist/jsQR.js',
        ];
        for (const s of srcs) {
          try {
            await new Promise((res, rej) => {
              const el = document.createElement('script');
              el.src = s;
              el.onload = res;
              el.onerror = () => { el.remove(); rej(new Error('load failed')); };
              document.head.appendChild(el);
            });
            if (window.jsQR) return;
          } catch {}
        }
        throw new Error('加载 jsQR 解码库失败（断网请运行 python pipeline/fetch_vendor.py）');
      })().finally(() => { jsQrLoadingPromise = null; });
      return jsQrLoadingPromise;
    }
    async function decodeQrFile(f) {
      const out = document.getElementById('qrDecodeOut');
      if (!f) return;
      out.value = '正在识别二维码...';
      const u = URL.createObjectURL(f);
      try {
        const img = await new Promise((res, rej) => {
          const im = new Image(); im.onload = () => res(im); im.onerror = () => rej(new Error('图片解码失败')); im.src = u;
        });
        if ('BarcodeDetector' in window) {
          try {
            const det = new BarcodeDetector({ formats: ['qr_code'] });
            const found = await det.detect(img);
            if (found && found.length) { out.value = found[0].rawValue; return; }
          } catch {}
        }
        await ensureJsQr();
        const c = document.createElement('canvas');
        c.width = img.width; c.height = img.height;
        const ctx = c.getContext('2d');
        ctx.drawImage(img, 0, 0);
        const idata = ctx.getImageData(0, 0, c.width, c.height);
        const code = window.jsQR(idata.data, c.width, c.height);
        out.value = code ? code.data : '未检测到有效二维码。';
      } catch (err) { out.value = '识别失败: ' + err.message; }
      finally { URL.revokeObjectURL(u); }
    }
    document.getElementById('qrDecodeInput').addEventListener('change', (e) => {
      const f = e.target.files[0];
      e.target.value = '';
      decodeQrFile(f);
    });
    document.getElementById('qrDecodeCopyBtn').addEventListener('click', async (e) => {
      const ok = await copyTextSafe(document.getElementById('qrDecodeOut').value);
      e.target.textContent = ok ? '已复制' : '失败';
      setTimeout(() => { e.target.textContent = '复制识别结果'; }, 1200);
    });


    // === 全局命令面板 (Ctrl+K) ===
    const CMD_TOOLS = [
      { label: '情报流与单篇抓取', view: 'intel', kw: 'intel news rss 情报 采集 抓取' },
      { label: '聚合搜索引擎 (本地文档 / GitHub / F-Droid / HN)', view: 'search', kw: 'search docs github fdroid hn searxng 搜索 笔记' },
      { label: '局域网免登录快传 & 共享剪贴板', view: 'share', kw: 'lan share clipboard file 局域网 快传 剪贴板 扫码' },
      { label: '批量图片压缩与格式转换', view: 'img', kw: 'image compress webp jpg png 压缩 图片' },
      { label: '证件平铺防盗水印', view: 'img', focus: 'wmText', kw: 'watermark 水印 证件 身份证' },
      { label: '图片交互裁剪 / 旋转 / 翻转', view: 'img', focus: 'cropCanvas', kw: 'crop rotate flip 裁剪 旋转 翻转' },
      { label: '长图纵向拼接 & 九宫格切图', view: 'img', focus: 'tool-img-stitch', kw: 'stitch grid split 长图 拼接 九宫格 切图' },
      { label: '本地离线 OCR 截图取字 (Ctrl+V)', view: 'img', focus: 'tool-ocr', kw: 'ocr 截图 识别 文字' },
      { label: '多图一键合成 PDF', view: 'pdf', focus: 'tool-img2pdf', kw: 'image pdf 图片转pdf 合成' },
      { label: 'PDF 合并 / 拆分 / 旋转 / 水印 / N-up 拼版', view: 'pdf', kw: 'pdf merge split rotate watermark nup 合并 拆分 页码' },
      { label: 'PDF 逐页转高清图片 (PNG / JPG)', view: 'pdf', focus: 'tool-pdf2img', kw: 'pdf image png jpg render 转图片 逐页' },
      { label: '离线网页归档库（稍后阅读 / FTS5 检索）', view: 'intel', focus: 'scrapeCard', kw: 'archive clip read later 归档 离线 稍后阅读' },
      { label: '本机 FFmpeg 音视频工坊（裁剪/提音频/GIF/压缩）', view: 'img', focus: 'tool-media', kw: 'ffmpeg video audio gif trim compress 视频 音频 剪辑 压缩' },
      { label: 'AI Agent MCP 接口配置', view: 'settings', focus: 'tool-mcp', kw: 'mcp agent cursor claude antigravity 接口' },
      { label: '纯本地离线 ZIP 打包与按需解包', view: 'crypto', focus: 'tool-zip-box', kw: 'zip archive compress unzip extract 压缩 解压 打包' },
      { label: 'JSON / CSV / Base64 / 时间戳 / 文本清洗', view: 'text', focus: 'textIn', kw: 'json csv base64 url timestamp sha256 格式化 编码' },
      { label: '纯离线二维码生成与识别', view: 'text', focus: 'qrText', kw: 'qr qrcode 二维码 生成 识别 扫码' },
      { label: '文本行级 Diff 对比 & 正则测试', view: 'text', focus: 'diffA', kw: 'diff regex 对比 正则' },
      { label: 'URL 追踪参数净化 & JWT 离线解码', view: 'text', focus: 'tool-url-jwt', kw: 'url clean jwt token 净化 追踪' },
      { label: '文件哈希校验与官方值比对 (SHA-256 / 512)', view: 'crypto', focus: 'tool-file-hash', kw: 'hash sha256 sha512 verify 校验 哈希 安装包' },
      { label: 'AES-256-GCM 本地隐私加密箱 (文件/文本)', view: 'crypto', focus: 'tool-aes-vault', kw: 'aes encrypt decrypt vault 加密 解密 隐私' },
      { label: '运行环境、采集源状态与备份迁移', view: 'settings', kw: 'settings backup pin 状态 备份 设置' },
    ];
    let cmdSel = 0;
    let cmdFiltered = CMD_TOOLS;
    function renderCmdList() {
      const q = document.getElementById('cmdInput').value.trim().toLowerCase();
      cmdFiltered = q ? CMD_TOOLS.filter(t => (t.label + ' ' + t.kw).toLowerCase().includes(q)) : CMD_TOOLS;
      cmdSel = Math.min(cmdSel, Math.max(0, cmdFiltered.length - 1));
      document.getElementById('cmdList').innerHTML = cmdFiltered.map((t, i) => `
        <button class="cmd-item ${i === cmdSel ? 'selected' : ''}" data-cmdidx="${i}">
          <span>${esc(t.label)}</span>
          <span class="mono muted">${esc(t.view)}</span>
        </button>
      `).join('') || '<div class="mono muted" style="padding:10px">无匹配工具</div>';
    }
    function execCmdItem(item) {
      if (!item) return;
      closeCmdPalette();
      switchView(item.view);
      if (item.focus) {
        const el = document.getElementById(item.focus);
        if (el) { el.scrollIntoView({ behavior: 'smooth', block: 'center' }); if (el.focus) el.focus(); }
      }
    }
    function openCmdPalette() {
      const bd = document.getElementById('cmdBackdrop');
      bd.classList.add('open');
      const inp = document.getElementById('cmdInput');
      inp.value = '';
      cmdSel = 0;
      renderCmdList();
      inp.focus();
    }
    function closeCmdPalette() { document.getElementById('cmdBackdrop').classList.remove('open'); }
    document.getElementById('openCmdBtn').addEventListener('click', openCmdPalette);
    document.getElementById('cmdBackdrop').addEventListener('click', (e) => { if (e.target.id === 'cmdBackdrop') closeCmdPalette(); });
    document.getElementById('cmdInput').addEventListener('input', () => { cmdSel = 0; renderCmdList(); });
    document.getElementById('cmdInput').addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown') { e.preventDefault(); cmdSel = (cmdSel + 1) % Math.max(1, cmdFiltered.length); renderCmdList(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); cmdSel = (cmdSel - 1 + Math.max(1, cmdFiltered.length)) % Math.max(1, cmdFiltered.length); renderCmdList(); }
      else if (e.key === 'Enter') { e.preventDefault(); execCmdItem(cmdFiltered[cmdSel]); }
    });
    document.getElementById('cmdList').addEventListener('click', (e) => {
      const b = e.target.closest('[data-cmdidx]');
      if (b) execCmdItem(cmdFiltered[Number(b.dataset.cmdidx)]);
    });

    // === 多图一键合成 PDF ===
    let img2PdfQueue = [];
    function renderImg2PdfList() {
      document.getElementById('img2PdfList').innerHTML = img2PdfQueue.map((f, idx) => `
        <div class="file-row mono">
          <span>${idx + 1}. ${esc(f.name)} (${(f.size/1024).toFixed(1)} KB)</span>
          <div class="meta-left">
            <button class="btn" data-i2pop="up" data-idx="${idx}">上移</button>
            <button class="btn" data-i2pop="down" data-idx="${idx}">下移</button>
            <button class="btn" data-i2pop="del" data-idx="${idx}">移除</button>
          </div>
        </div>
      `).join('');
    }
    document.getElementById('img2PdfInput').addEventListener('change', (e) => {
      img2PdfQueue = img2PdfQueue.concat(Array.from(e.target.files).filter(f => f.type.startsWith('image/') || /\.(png|jpe?g|webp|bmp)$/i.test(f.name)));
      e.target.value = '';
      renderImg2PdfList();
    });
    document.getElementById('img2PdfClearBtn').addEventListener('click', () => { img2PdfQueue = []; renderImg2PdfList(); });
    document.getElementById('img2PdfList').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-i2pop]');
      if (!btn) return;
      const idx = Number(btn.dataset.idx), op = btn.dataset.i2pop;
      if (op === 'up' && idx > 0) [img2PdfQueue[idx - 1], img2PdfQueue[idx]] = [img2PdfQueue[idx], img2PdfQueue[idx - 1]];
      else if (op === 'down' && idx < img2PdfQueue.length - 1) [img2PdfQueue[idx + 1], img2PdfQueue[idx]] = [img2PdfQueue[idx], img2PdfQueue[idx + 1]];
      else if (op === 'del') img2PdfQueue.splice(idx, 1);
      renderImg2PdfList();
    });
    async function fileToNormalizedImage(file) {
      const rawBytes = new Uint8Array(await file.arrayBuffer());
      if (rawBytes.length >= 4 && rawBytes[0] === 0xff && rawBytes[1] === 0xd8 && rawBytes[2] === 0xff) {
        return { kind: 'jpg', bytes: rawBytes };
      }
      if (rawBytes.length >= 8 && rawBytes[0] === 0x89 && rawBytes[1] === 0x50 && rawBytes[2] === 0x4e && rawBytes[3] === 0x47) {
        return { kind: 'png', bytes: rawBytes };
      }
      const u = URL.createObjectURL(file);
      try {
        const img = await new Promise((res, rej) => { const im = new Image(); im.onload = () => res(im); im.onerror = () => rej(new Error('图片解码失败')); im.src = u; });
        const c = document.createElement('canvas');
        c.width = img.width; c.height = img.height;
        c.getContext('2d').drawImage(img, 0, 0);
        const blob = await new Promise((res, rej) => c.toBlob(b => b ? res(b) : rej(new Error('PNG 转换失败')), 'image/png'));
        return { kind: 'png', bytes: new Uint8Array(await blob.arrayBuffer()) };
      } finally { URL.revokeObjectURL(u); }
    }
    document.getElementById('img2PdfBtn').addEventListener('click', async (ev) => {
      const _btn = ev.currentTarget; if (_btn.disabled) return; _btn.disabled = true;
      try {
      const st = document.getElementById('img2PdfStatus');
      if (!img2PdfQueue.length) { st.textContent = '请先添加至少 1 张图片。'; return; }
      const mode = document.getElementById('img2PdfPage').value;
      try {
        await ensurePdfLib(st);
        st.textContent = '正在本地合成 PDF...';
        const doc = await PDFLib.PDFDocument.create();
        for (const f of img2PdfQueue) {
          const norm = await fileToNormalizedImage(f);
          const emb = norm.kind === 'jpg' ? await doc.embedJpg(norm.bytes) : await doc.embedPng(norm.bytes);
          if (mode === 'a4') {
            const pw = 595.28, ph = 841.89, pad = 24;
            const page = doc.addPage([pw, ph]);
            const sc = Math.min((pw - pad * 2) / emb.width, (ph - pad * 2) / emb.height);
            const dw = emb.width * sc, dh = emb.height * sc;
            page.drawImage(emb, { x: (pw - dw) / 2, y: (ph - dh) / 2, width: dw, height: dh });
          } else {
            const page = doc.addPage([emb.width, emb.height]);
            page.drawImage(emb, { x: 0, y: 0, width: emb.width, height: emb.height });
          }
        }
        const bytes = await doc.save();
        downloadBlob(new Blob([bytes], { type: 'application/pdf' }), 'images-merged.pdf');
        st.textContent = `合成完成：共 ${img2PdfQueue.length} 页，${(bytes.length / 1024).toFixed(1)} KB`;
      } catch (e) { st.textContent = '合成失败: ' + e.message; }
      } finally { _btn.disabled = false; }
    });

    // === 长图拼接 & 网格切图 ===
    async function loadImgEl(file) {
      const u = URL.createObjectURL(file);
      try {
        return await new Promise((res, rej) => { const im = new Image(); im.onload = () => res(im); im.onerror = () => rej(new Error(file.name + ' 解码失败')); im.src = u; });
      } finally { URL.revokeObjectURL(u); }
    }
    document.getElementById('stitchRunBtn').addEventListener('click', async (ev) => {
      const _btn = ev.currentTarget; if (_btn.disabled) return; _btn.disabled = true;
      try {
      const files = Array.from(document.getElementById('stitchInput').files);
      const st = document.getElementById('stitchStatus');
      if (files.length < 2) { st.textContent = '请至少选择 2 张图片进行拼接。'; return; }
      const dir = document.getElementById('stitchDir').value;
      st.textContent = '正在本地拼接...';
      try {
        const imgs = [];
        for (const f of files) imgs.push(await loadImgEl(f));
        const c = document.createElement('canvas');
        const ctx = c.getContext('2d');
        if (dir === 'v') {
          const targetW = Math.max(...imgs.map(i => i.width));
          const heights = imgs.map(i => Math.round(i.height * (targetW / i.width)));
          c.width = targetW;
          c.height = heights.reduce((a, b) => a + b, 0);
          let y = 0;
          imgs.forEach((im, idx) => { ctx.drawImage(im, 0, y, targetW, heights[idx]); y += heights[idx]; });
        } else {
          const targetH = Math.max(...imgs.map(i => i.height));
          const widths = imgs.map(i => Math.round(i.width * (targetH / i.height)));
          c.height = targetH;
          c.width = widths.reduce((a, b) => a + b, 0);
          let x = 0;
          imgs.forEach((im, idx) => { ctx.drawImage(im, x, 0, widths[idx], targetH); x += widths[idx]; });
        }
        const blob = await new Promise((res, rej) => c.toBlob(b => b ? res(b) : rej(new Error('图片尺寸过大超出浏览器画布限制')), 'image/png'));
        downloadBlob(blob, 'stitched.png');
        st.textContent = `拼接完成：${c.width}x${c.height}，${(blob.size / 1024).toFixed(1)} KB`;
      } catch (e) { st.textContent = '拼接失败: ' + e.message; }
      } finally { _btn.disabled = false; }
    });
    document.getElementById('gridRunBtn').addEventListener('click', async (ev) => {
      const _btn = ev.currentTarget; if (_btn.disabled) return; _btn.disabled = true;
      try {
      const f = document.getElementById('gridInput').files[0];
      const st = document.getElementById('gridStatus');
      if (!f) { st.textContent = '请先选择 1 张图片。'; return; }
      const rows = Math.min(6, Math.max(1, Number(document.getElementById('gridRows').value) || 3));
      const cols = Math.min(6, Math.max(1, Number(document.getElementById('gridCols').value) || 3));
      st.textContent = `正在切分为 ${rows}×${cols} 块...`;
      try {
        const img = await loadImgEl(f);
        const tw = Math.floor(img.width / cols), th = Math.floor(img.height / rows);
        if (tw < 1 || th < 1) throw new Error('图片分辨率过小，无法按此行列数切分');
        const stem = f.name.replace(/\.[^.]+$/, '');
        let idx = 0;
        for (let r = 0; r < rows; r++) {
          for (let col = 0; col < cols; col++) {
            idx++;
            const c = document.createElement('canvas');
            c.width = tw; c.height = th;
            c.getContext('2d').drawImage(img, col * tw, r * th, tw, th, 0, 0, tw, th);
            const blob = await new Promise(res => c.toBlob(res, 'image/png'));
            if (blob) {
              downloadBlob(blob, `${stem}_${r + 1}x${col + 1}.png`);
              await new Promise(res => setTimeout(res, 120));
            }
          }
        }
        st.textContent = `切图完成：共导出 ${idx} 张 (${tw}x${th})`;
      } catch (e) { st.textContent = '切图失败: ' + e.message; }
      } finally { _btn.disabled = false; }
    });

    // === URL 追踪参数净化 & JWT 离线解码 ===
    const DIRTY_PARAMS = new Set([
      'utm_source','utm_medium','utm_campaign','utm_term','utm_content','utm_id',
      'spm','spm_id_from','from_spmid','vd_source','share_source','share_medium','share_plat','share_session_id',
      'fbclid','gclid','dclid','msclkid','igshid','si','yclid','mc_cid','mc_eid','_hsenc','_hsmi','ref_src','ref_url'
    ]);
    let lastCleanedUrl = '';
    document.getElementById('urlCleanBtn').addEventListener('click', () => {
      const raw = document.getElementById('urlCleanIn').value.trim();
      const out = document.getElementById('urlCleanOut');
      if (!raw) { out.value = '请先输入 URL。'; return; }
      try {
        const u = new URL(raw);
        const removed = [];
        const kept = [];
        for (const [k, v] of Array.from(u.searchParams.entries())) {
          if (DIRTY_PARAMS.has(k.toLowerCase()) || k.toLowerCase().startsWith('utm_')) {
            removed.push(k);
            u.searchParams.delete(k);
          } else {
            kept.push(`${k}=${v}`);
          }
        }
        lastCleanedUrl = u.toString();
        out.value = `净化后: ${lastCleanedUrl}\n已剔除 (${removed.length}): ${removed.join(', ') || '无'}\n保留参数 (${kept.length}): ${kept.join(' & ') || '无'}`;
      } catch (e) { lastCleanedUrl = ''; out.value = '无效的 URL: ' + e.message; }
    });
    document.getElementById('urlCleanCopyBtn').addEventListener('click', async (e) => {
      if (!lastCleanedUrl) return;
      const ok = await copyTextSafe(lastCleanedUrl);
      e.target.textContent = ok ? '已复制' : '失败';
      setTimeout(() => { e.target.textContent = '复制净链接'; }, 1200);
    });
    function b64UrlDecodeUtf8(seg) {
      let s = seg.replace(/-/g, '+').replace(/_/g, '/');
      while (s.length % 4) s += '=';
      return base64ToUtf8(s);
    }
    document.getElementById('jwtDecodeBtn').addEventListener('click', () => {
      const tok = document.getElementById('jwtIn').value.trim();
      const out = document.getElementById('jwtOut');
      const parts = tok.split('.');
      if (parts.length < 2) { out.value = '无效 JWT 格式（应包含点号分隔的 Header.Payload.Signature）。'; return; }
      try {
        const hdr = JSON.parse(b64UrlDecodeUtf8(parts[0]));
        const pay = JSON.parse(b64UrlDecodeUtf8(parts[1]));
        let expNote = '未设置 exp 过期时间';
        if (typeof pay.exp === 'number') {
          const ms = pay.exp * 1000;
          expNote = (Date.now() > ms ? '[已过期] ' : '[有效期内] ') + new Date(ms).toLocaleString();
        }
        out.value = `状态: ${expNote}\n\nHeader:\n${JSON.stringify(hdr, null, 2)}\n\nPayload:\n${JSON.stringify(pay, null, 2)}`;
      } catch (e) { out.value = 'JWT 解码失败: ' + e.message; }
    });

    // === 文件哈希校验与官方值比对 ===
    let lastFileHashes = { sha256: '', sha512: '' };
    function updateHashMatch() {
      const expect = document.getElementById('hashExpectIn').value.trim().toLowerCase().replace(/\s+/g, '');
      const el = document.getElementById('hashMatchStatus');
      if (!expect || !lastFileHashes.sha256) { el.innerHTML = ''; return; }
      if (expect === lastFileHashes.sha256 || (lastFileHashes.sha512 && expect === lastFileHashes.sha512)) {
        el.innerHTML = '<span class="badge-pass">[PASS] 校验值完全一致，文件未被篡改</span>';
      } else {
        el.innerHTML = '<span class="badge-fail">[MISMATCH] 校验值不匹配，请核对文件来源</span>';
      }
    }
    async function computeFileHash(file) {
      if (!file) return;
      const out = document.getElementById('hashOut');
      if (file.size > 200 * 1024 * 1024) { out.value = '文件超过 200MB，为防浏览器内存溢出已跳过。'; return; }
      out.value = `正在计算 ${file.name} (${(file.size / 1024 / 1024).toFixed(2)} MB)...`;
      try {
        const buf = await file.arrayBuffer();
        let sha256 = '';
        let sha512 = '';
        try {
          const wr = await runBgWorker('hash', { buffer: buf }, [buf]);
          sha256 = wr.sha256 || '';
          sha512 = wr.sha512 || '（非 HTTPS 局域网环境仅计算 SHA-256）';
        } catch {
          const bytes = new Uint8Array(await file.arrayBuffer());
          sha256 = await sha256BytesHex(bytes);
          sha512 = '（非 HTTPS 局域网环境仅计算 SHA-256）';
          if (window.crypto && crypto.subtle && window.isSecureContext) {
            const b512 = await crypto.subtle.digest('SHA-512', bytes);
            sha512 = Array.from(new Uint8Array(b512)).map(b => b.toString(16).padStart(2, '0')).join('');
          }
        }
        lastFileHashes = { sha256, sha512: sha512.length === 128 ? sha512 : '' };
        out.value = `文件: ${file.name} (${file.size.toLocaleString()} bytes)\nSHA-256: ${sha256}\nSHA-512: ${sha512}`;
        updateHashMatch();
      } catch (err) {
        lastFileHashes = { sha256: '', sha512: '' };
        out.value = '哈希计算失败: ' + err.message;
      }
    }
    const hashDrop = document.getElementById('hashDrop');
    const hashFileInput = document.getElementById('hashFileInput');
    hashDrop.addEventListener('click', () => hashFileInput.click());
    hashFileInput.addEventListener('change', (e) => { const f = e.target.files[0]; e.target.value = ''; computeFileHash(f); });
    hashDrop.addEventListener('dragover', (e) => { e.preventDefault(); hashDrop.classList.add('dragover'); });
    hashDrop.addEventListener('dragleave', () => hashDrop.classList.remove('dragover'));
    hashDrop.addEventListener('drop', (e) => { e.preventDefault(); hashDrop.classList.remove('dragover'); computeFileHash(e.dataTransfer.files[0]); });
    document.getElementById('hashExpectIn').addEventListener('input', updateHashMatch);
    document.getElementById('hashCopyBtn').addEventListener('click', async (e) => {
      if (!lastFileHashes.sha256) return;
      const ok = await copyTextSafe(lastFileHashes.sha256);
      e.target.textContent = ok ? '已复制' : '失败';
      setTimeout(() => { e.target.textContent = '复制 SHA-256'; }, 1200);
    });

    // === AES-256-GCM 零知识本地加密箱 ===
    if (!(window.crypto && crypto.subtle && window.isSecureContext)) {
      document.getElementById('aesCtxWarn').textContent = '提示：当前为非 HTTPS 局域网 HTTP，浏览器已禁用 WebCrypto。请在本机 127.0.0.1 或 HTTPS (GitHub Pages) 下使用 AES-256-GCM 加密箱。';
    }
    async function deriveAesKey(password, salt) {
      if (!(window.crypto && crypto.subtle && window.isSecureContext)) {
        throw new Error('需要安全上下文 (localhost / HTTPS) 才能调用硬件 WebCrypto AES-256-GCM');
      }
      const keyMat = await crypto.subtle.importKey('raw', new TextEncoder().encode(password), 'PBKDF2', false, ['deriveKey']);
      return crypto.subtle.deriveKey(
        { name: 'PBKDF2', salt, iterations: 200000, hash: 'SHA-256' },
        keyMat,
        { name: 'AES-GCM', length: 256 },
        false,
        ['encrypt', 'decrypt']
      );
    }
    async function aesEncryptBytes(plainBytes, password) {
      const salt = crypto.getRandomValues(new Uint8Array(16));
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const key = await deriveAesKey(password, salt);
      const cipher = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, key, plainBytes));
      const out = new Uint8Array(4 + 16 + 12 + cipher.length);
      out.set([0x4c, 0x42, 0x58, 0x31], 0); // "LBX1"
      out.set(salt, 4); out.set(iv, 20); out.set(cipher, 32);
      return out;
    }
    async function aesDecryptBytes(packBytes, password) {
      if (packBytes.length < 48 || packBytes[0] !== 0x4c || packBytes[1] !== 0x42 || packBytes[2] !== 0x58 || packBytes[3] !== 0x31) {
        throw new Error('不是有效的 LocalBox 加密格式 (LBX1)');
      }
      const salt = packBytes.slice(4, 20);
      const iv = packBytes.slice(20, 32);
      const cipher = packBytes.slice(32);
      const key = await deriveAesKey(password, salt);
      try {
        return new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv }, key, cipher));
      } catch {
        throw new Error('解密失败：口令错误或密文已损坏');
      }
    }
    document.getElementById('aesEncFileBtn').addEventListener('click', async (e) => {
      const btn = e.currentTarget;
      const st = document.getElementById('aesFileStatus');
      const pwd = document.getElementById('aesPass').value;
      const f = relayInputs.aes || document.getElementById('aesFileInput').files[0];
      if (!pwd || !f) { st.textContent = '请填写口令并选择文件。'; return; }
      if (f.size > 60 * 1024 * 1024) { st.textContent = '单文件加密上限 60MB。'; return; }
      btn.disabled = true;
      st.textContent = '正在本地派生密钥并加密...';
      try {
        const enc = await aesEncryptBytes(new Uint8Array(await f.arrayBuffer()), pwd);
        downloadBlob(new Blob([enc], { type: 'application/octet-stream' }), f.name + '.lbenc');
        st.textContent = `加密完成：已导出 ${f.name}.lbenc (${(enc.length / 1024).toFixed(1)} KB)`;
      } catch (err) { st.textContent = err.message; }
      finally { btn.disabled = false; }
    });
    document.getElementById('aesDecFileBtn').addEventListener('click', async (e) => {
      const btn = e.currentTarget;
      const st = document.getElementById('aesFileStatus');
      const pwd = document.getElementById('aesPass').value;
      const f = relayInputs.aes || document.getElementById('aesFileInput').files[0];
      if (!pwd || !f) { st.textContent = '请填写口令并选择 .lbenc 文件。'; return; }
      if (f.size > 65 * 1024 * 1024) { st.textContent = '单文件解密上限 65MB。'; return; }
      btn.disabled = true;
      st.textContent = '正在本地校验并解密...';
      try {
        const plain = await aesDecryptBytes(new Uint8Array(await f.arrayBuffer()), pwd);
        const outName = f.name.endsWith('.lbenc') ? f.name.slice(0, -6) : ('decrypted_' + f.name);
        downloadBlob(new Blob([plain], { type: 'application/octet-stream' }), outName);
        st.textContent = `解密成功：已还原 ${outName} (${(plain.length / 1024).toFixed(1)} KB)`;
      } catch (err) { st.textContent = err.message; }
      finally { btn.disabled = false; }
    });
    document.getElementById('aesEncTextBtn').addEventListener('click', async (e) => {
      const btn = e.currentTarget;
      const st = document.getElementById('aesTextStatus');
      const pwd = document.getElementById('aesPass').value;
      const txt = document.getElementById('aesTextIn').value;
      if (!pwd || !txt) { st.textContent = '请填写口令与明文。'; return; }
      btn.disabled = true;
      try {
        const enc = await aesEncryptBytes(new TextEncoder().encode(txt), pwd);
        let bin = ''; enc.forEach(b => { bin += String.fromCharCode(b); });
        document.getElementById('aesTextOut').value = 'LBX1:' + btoa(bin);
        st.textContent = '加密完成';
      } catch (err) { st.textContent = err.message; }
      finally { btn.disabled = false; }
    });
    document.getElementById('aesDecTextBtn').addEventListener('click', async (e) => {
      const btn = e.currentTarget;
      const st = document.getElementById('aesTextStatus');
      const pwd = document.getElementById('aesPass').value;
      const raw = document.getElementById('aesTextIn').value.trim();
      if (!pwd || !raw) { st.textContent = '请填写口令与密文。'; return; }
      btn.disabled = true;
      try {
        const b64 = (raw.startsWith('LBX1:') ? raw.slice(5) : raw).replace(/\s+/g, '');
        const bin = atob(b64);
        const bytes = Uint8Array.from(bin, c => c.charCodeAt(0));
        const plain = await aesDecryptBytes(bytes, pwd);
        document.getElementById('aesTextOut').value = new TextDecoder().decode(plain);
        st.textContent = '解密成功';
      } catch (err) { st.textContent = err.message; }
      finally { btn.disabled = false; }
    });
    document.getElementById('aesCopyTextBtn').addEventListener('click', async (e) => {
      const ok = await copyTextSafe(document.getElementById('aesTextOut').value);
      e.target.textContent = ok ? '已复制' : '失败';
      setTimeout(() => { e.target.textContent = '复制结果'; }, 1200);
    });


    // === 工具间内存接力 (In-Memory Tool Relay) ===
    const relayInputs = { pdfWm: null, pdf2Img: null, aes: null, media: null };
    document.getElementById('mediaInput').addEventListener('change', () => { relayInputs.media = null; });
    let currentRelay = null;
    document.getElementById('pdfWmInput').addEventListener('change', () => { relayInputs.pdfWm = null; });
    document.getElementById('pdf2ImgInput').addEventListener('change', () => { relayInputs.pdf2Img = null; });
    document.getElementById('aesFileInput').addEventListener('change', () => { relayInputs.aes = null; });

    function offerRelay(blob, filename) {
      if (!blob || !filename) return;
      currentRelay = { blob, filename };
      const bar = document.getElementById('relayBar');
      const lbl = document.getElementById('relayLabel');
      const acts = document.getElementById('relayActions');
      const mime = (blob.type || '').toLowerCase();
      const isImg = mime.startsWith('image/') || /\.(png|jpe?g|webp|bmp|gif)$/i.test(filename);
      const isPdf = mime === 'application/pdf' || /\.pdf$/i.test(filename);
      const isMedia = mime.startsWith('video/') || mime.startsWith('audio/') || /\.(mp4|mkv|mov|webm|mp3|wav|m4a)$/i.test(filename);
      lbl.textContent = `接力产物: ${filename} (${(blob.size / 1024).toFixed(1)} KB) ->`;
      const btns = [];
      if (isImg) {
        btns.push(['wm', '加水印'], ['crop', '裁剪旋转'], ['img2pdf', '加入多图PDF'], ['qrdec', '识别二维码']);
        if (serverInfo || (window.LocalBoxAndroid && typeof window.LocalBoxAndroid.beginOcr === 'function')) btns.push(['ocr', 'OCR取字']);
      } else if (isPdf) {
        btns.push(['pdf2img', '转图片'], ['pdfmerge', '加入合并'], ['pdfwm', '加水印']);
      } else if (isMedia && serverInfo && serverInfo.ffmpeg_available) {
        btns.push(['media', '音视频工坊']);
      }
      btns.push(['aes', 'AES加密'], ['hash', '算哈希']);
      if (serverInfo) btns.push(['lan', '局域网快传']);
      acts.innerHTML = btns.map(([k, text]) => `<button class="btn" data-relay="${k}">${text}</button>`).join('');
      bar.classList.add('open');
    }
    document.getElementById('relayCloseBtn').addEventListener('click', () => {
      document.getElementById('relayBar').classList.remove('open');
    });
    document.getElementById('relayActions').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-relay]');
      if (!btn || !currentRelay) return;
      const target = btn.dataset.relay;
      const f = new File([currentRelay.blob], currentRelay.filename, { type: currentRelay.blob.type || 'application/octet-stream' });
      if (target === 'wm') {
        switchView('img'); loadWatermarkFile(f);
        document.getElementById('wmText').scrollIntoView({ behavior: 'smooth', block: 'center' });
      } else if (target === 'crop') {
        switchView('img'); loadCropFile(f);
        document.getElementById('cropCanvas').scrollIntoView({ behavior: 'smooth', block: 'center' });
      } else if (target === 'img2pdf') {
        switchView('pdf'); img2PdfQueue.push(f); renderImg2PdfList();
        document.getElementById('img2PdfStatus').textContent = `已接力加入: ${f.name}（共 ${img2PdfQueue.length} 张）`;
        document.getElementById('tool-img2pdf').scrollIntoView({ behavior: 'smooth', block: 'center' });
      } else if (target === 'ocr') {
        switchView('img'); ocrPendingBlob = f;
        document.getElementById('tool-ocr').scrollIntoView({ behavior: 'smooth', block: 'center' });
        executeOcr(f);
      } else if (target === 'qrdec') {
        switchView('text');
        document.getElementById('qrDecodeOut').scrollIntoView({ behavior: 'smooth', block: 'center' });
        decodeQrFile(f);
      } else if (target === 'pdf2img') {
        switchView('pdf'); relayInputs.pdf2Img = f;
        document.getElementById('pdf2ImgInput').value = '';
        document.getElementById('pdf2ImgStatus').textContent = `已接力载入: ${f.name}，点击“导出图片”。`;
        document.getElementById('tool-pdf2img').scrollIntoView({ behavior: 'smooth', block: 'center' });
      } else if (target === 'pdfmerge') {
        switchView('pdf'); pdfQueue.push(f); renderPdfQueue();
        document.getElementById('pdfStatus').textContent = `已接力加入: ${f.name}（共 ${pdfQueue.length} 个 PDF）`;
      } else if (target === 'pdfwm') {
        switchView('pdf'); relayInputs.pdfWm = f;
        document.getElementById('pdfWmInput').value = '';
        document.getElementById('pdfWmStatus').textContent = `已接力载入: ${f.name}，点击“生成并下载”。`;
        document.getElementById('pdfWmText').scrollIntoView({ behavior: 'smooth', block: 'center' });
      } else if (target === 'aes') {
        switchView('crypto'); relayInputs.aes = f;
        document.getElementById('aesFileInput').value = '';
        document.getElementById('aesFileStatus').textContent = `已接力载入: ${f.name}，填好口令即可加密/解密。`;
        document.getElementById('tool-aes-vault').scrollIntoView({ behavior: 'smooth', block: 'center' });
      } else if (target === 'hash') {
        switchView('crypto');
        document.getElementById('tool-file-hash').scrollIntoView({ behavior: 'smooth', block: 'center' });
        computeFileHash(f);
      } else if (target === 'media') {
        switchView('img'); relayInputs.media = f;
        document.getElementById('mediaInput').value = '';
        document.getElementById('mediaStatus').textContent = `已接力载入: ${f.name}，选择操作后点击“开始处理”。`;
        document.getElementById('tool-media').scrollIntoView({ behavior: 'smooth', block: 'center' });
      } else if (target === 'lan') {
        switchView('share');
        uploadLanFiles([f]);
      }
    });

    // === 离线网页归档库（稍后阅读 + 自动 FTS5 索引） ===
    let lastScrapeData = null;
    async function loadArchives() {
      if (!serverInfo || !ensurePinIfNeeded()) return;
      const box = document.getElementById('archiveList');
      try {
        const res = await fetch('./api/clips', { cache: 'no-store', headers: apiHeaders() });
        const d = await res.json().catch(() => ({}));
        if (clearPinOn401(res)) { box.innerHTML = `<div class="mono muted">${esc(d.error || 'PIN 错误')}</div>`; return; }
        if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
        const list = d.clips || [];
        box.innerHTML = list.map(c => `
          <div class="file-row mono">
            <span>${esc(c.title)} <span class="muted">(${(c.size/1024).toFixed(1)} KB)</span></span>
            <div class="meta-left">
              <button class="btn" data-arcop="view" data-name="${esc(c.name)}">查看</button>
              <button class="btn" data-arcop="del" data-name="${esc(c.name)}">删除</button>
            </div>
          </div>
        `).join('') || '<div class="mono muted">暂无离线网页归档。抓取任意网页后点“归档到本地”即可永久保存。</div>';
      } catch (e) { box.innerHTML = `<div class="mono muted">加载失败: ${esc(e.message)}</div>`; }
    }
    document.getElementById('saveArchiveBtn').addEventListener('click', async (ev) => {
      const btn = ev.currentTarget;
      const meta = document.getElementById('scrapeMeta');
      if (!serverInfo || !lastScrapeData || !lastScrapeData.content) { meta.textContent = '请先抓取一篇网页正文。'; return; }
      if (!ensurePinIfNeeded()) return;
      btn.disabled = true;
      try {
        const res = await fetch('./api/clips', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', ...apiHeaders('clip_archive') },
          body: JSON.stringify(lastScrapeData),
        });
        const d = await res.json().catch(() => ({}));
        if (clearPinOn401(res)) { meta.textContent = d.message || 'PIN 错误'; return; }
        if (!res.ok || !d.ok) throw new Error(d.message || res.status);
        meta.textContent = `已归档至离线库: ${d.name}（已自动纳入本地文档全文检索）`;
        if (document.getElementById('archivePanel').style.display !== 'none') loadArchives();
      } catch (e) { meta.textContent = '归档失败: ' + e.message; }
      finally { btn.disabled = false; }
    });
    document.getElementById('toggleArchivesBtn').addEventListener('click', () => {
      const panel = document.getElementById('archivePanel');
      const opening = panel.style.display === 'none';
      panel.style.display = opening ? 'block' : 'none';
      if (opening) loadArchives();
    });
    document.getElementById('reloadArchivesBtn').addEventListener('click', loadArchives);
    document.getElementById('archiveList').addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-arcop]');
      if (!btn || btn.disabled || !ensurePinIfNeeded()) return;
      const { arcop, name } = btn.dataset;
      const meta = document.getElementById('scrapeMeta');
      const out = document.getElementById('scrapeOut');
      btn.disabled = true;
      try {
        if (arcop === 'view') {
          const res = await fetch('./api/clips/' + encodeURIComponent(name), { cache: 'no-store', headers: apiHeaders() });
          const d = await res.json().catch(() => ({}));
          if (clearPinOn401(res)) { meta.textContent = d.error || 'PIN 错误'; return; }
          if (!res.ok || !d.ok) throw new Error(d.error || res.status);
          meta.textContent = `[离线归档] ${name}`;
          out.style.display = 'block';
          out.value = d.content || '';
          document.getElementById('copyScrapeBtn').style.display = 'inline-block';
        } else if (arcop === 'del') {
          const res = await fetch('./api/clips/' + encodeURIComponent(name), { method: 'DELETE', headers: apiHeaders('clip_delete') });
          const d = await res.json().catch(() => ({}));
          if (clearPinOn401(res)) { meta.textContent = d.message || 'PIN 错误'; return; }
          if (!res.ok || !d.ok) throw new Error(d.message || res.status);
          meta.textContent = `已删除离线归档: ${name}`;
          await loadArchives();
        }
      } catch (err) { meta.textContent = '操作失败: ' + err.message; }
      finally { btn.disabled = false; }
    });

    // === SSE 零轮询实时同步（剪贴板 / 快传文件 / 归档 / 情报自动刷新） ===
    let sseAbort = null;
    let sseRetryTimer = null;
    function stopSseStream() {
      if (sseRetryTimer) { clearTimeout(sseRetryTimer); sseRetryTimer = null; }
      if (sseAbort) { sseAbort.abort(); sseAbort = null; }
    }
    async function startSseStream() {
      if (!serverInfo || window.LocalBoxAndroid) return;
      if (serverInfo.auth_required && !cachedPin) return;
      stopSseStream();
      const ac = new AbortController();
      sseAbort = ac;
      try {
        const res = await fetch('./api/events', { cache: 'no-store', headers: apiHeaders(), signal: ac.signal });
        if (clearPinOn401(res)) return;
        if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buf = '';
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          const frames = buf.split(/\r?\n\r?\n/);
          buf = frames.pop() || '';
          for (const frame of frames) {
            const dataLine = frame.split(/\r?\n/).find(l => l.startsWith('data:'));
            if (!dataLine) continue;
            try {
              const ev = JSON.parse(dataLine.slice(5).trim());
              if (ev.kind === 'clip' && document.getElementById('view-share').classList.contains('active')) {
                if (document.activeElement === document.getElementById('clipText')) {
                  document.getElementById('clipStatus').textContent = '远端剪贴板已更新，点“拉取最新”获取。';
                } else {
                  loadClipboard();
                }
              } else if (ev.kind === 'files' && document.getElementById('view-share').classList.contains('active')) {
                loadLanFiles();
              } else if (ev.kind === 'clips' && document.getElementById('archivePanel').style.display !== 'none') {
                loadArchives();
              } else if (ev.kind === 'intel') {
                loadIntel();
              }
            } catch {}
          }
        }
      } catch (err) {
        if (err && err.name === 'AbortError') return;
      }
      if (sseAbort === ac && serverInfo && (!serverInfo.auth_required || cachedPin)) {
        sseRetryTimer = setTimeout(startSseStream, 5000);
      }
    }
    window.addEventListener('beforeunload', stopSseStream);

    // === PDF 逐页转高清图片 (pdf.js 懒加载 + 离线优先) ===
    let pdfJsLoadingPromise = null;
    let pdfJsIsLocal = false;
    let pdfJsWorkerUrl = '';
    function loadScriptTag(src) {
      return new Promise((res, rej) => {
        const el = document.createElement('script');
        el.src = src;
        el.onload = res;
        el.onerror = () => { el.remove(); rej(new Error('load failed')); };
        document.head.appendChild(el);
      });
    }
    async function ensurePdfJs(statusEl) {
      if (window.pdfjsLib && window.pdfjsLib.GlobalWorkerOptions.workerSrc) return;
      if (pdfJsLoadingPromise) return pdfJsLoadingPromise;
      pdfJsLoadingPromise = (async () => {
        const srcs = [
          ['./vendor/pdf.min.js', './vendor/pdf.worker.min.js', true],
          ['https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build/pdf.min.js', 'https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build/pdf.worker.min.js', false],
          ['https://unpkg.com/pdfjs-dist@3.11.174/build/pdf.min.js', 'https://unpkg.com/pdfjs-dist@3.11.174/build/pdf.worker.min.js', false],
        ];
        for (const [s, w, isLocal] of srcs) {
          try {
            if (statusEl) statusEl.textContent = isLocal ? '检查本地 pdf.js...' : '正在按需加载 pdf.js...';
            if (!window.pdfjsLib) await loadScriptTag(s);
            if (window.pdfjsLib) {
              pdfJsIsLocal = isLocal;
              pdfJsWorkerUrl = w;
              window.pdfjsLib.GlobalWorkerOptions.workerSrc = w;
              if (!isLocal && !(window.pdfjsWorker && window.pdfjsWorker.WorkerMessageHandler)) {
                try { await loadScriptTag(w); } catch {}
              }
              return;
            }
          } catch {}
        }
        throw new Error('加载 pdf.js 失败（断网请运行 python pipeline/fetch_vendor.py）');
      })().finally(() => { pdfJsLoadingPromise = null; });
      return pdfJsLoadingPromise;
    }

    document.getElementById('pdf2ImgBtn').addEventListener('click', async (ev) => {
      const _btn = ev.currentTarget;
      if (_btn.disabled) return;
      _btn.disabled = true;
      const st = document.getElementById('pdf2ImgStatus');
      const file = relayInputs.pdf2Img || document.getElementById('pdf2ImgInput').files[0];
      if (!file) { st.textContent = '请先选择 PDF 文件。'; _btn.disabled = false; return; }
      const fmt = document.getElementById('pdf2ImgFmt').value || 'image/png';
      const ext = fmt === 'image/jpeg' ? 'jpg' : 'png';
      const scale = Math.min(3, Math.max(1, Number(document.getElementById('pdf2ImgScale').value) || 2));
      const rangeExpr = document.getElementById('pdf2ImgRange').value.trim();
      let pdfDoc = null;
      try {
        await ensurePdfJs(st);
        st.textContent = '正在解析 PDF 页面...';
        const rawBytes = new Uint8Array(await file.arrayBuffer());
        if (pdfJsIsLocal) {
          try {
            pdfDoc = await window.pdfjsLib.getDocument({ data: rawBytes.slice() }).promise;
          } catch {
            if (!(window.pdfjsWorker && window.pdfjsWorker.WorkerMessageHandler) && pdfJsWorkerUrl) {
              try { await loadScriptTag(pdfJsWorkerUrl); } catch {}
            }
            pdfDoc = await window.pdfjsLib.getDocument({ data: rawBytes.slice(), disableWorker: true }).promise;
          }
        } else {
          pdfDoc = await window.pdfjsLib.getDocument({ data: rawBytes, disableWorker: true }).promise;
        }
        const total = pdfDoc.numPages;
        const indices = rangeExpr
          ? parsePageRange(rangeExpr, total)
          : Array.from({ length: total }, (_, i) => i);
        if (!indices.length) { st.textContent = `页码无效（原文档共 ${total} 页）。`; return; }
        const stem = file.name.replace(/\.pdf$/i, '');
        let firstOut = null;
        for (let k = 0; k < indices.length; k++) {
          const pno = indices[k] + 1;
          st.textContent = `正在渲染第 ${pno} 页 (${k + 1}/${indices.length})...`;
          const page = await pdfDoc.getPage(pno);
          const vp = page.getViewport({ scale });
          const c = document.createElement('canvas');
          c.width = Math.round(vp.width);
          c.height = Math.round(vp.height);
          const ctx = c.getContext('2d');
          if (fmt === 'image/jpeg') {
            ctx.fillStyle = '#ffffff';
            ctx.fillRect(0, 0, c.width, c.height);
          }
          await page.render({ canvasContext: ctx, viewport: vp }).promise;
          const blob = await new Promise((res, rej) => c.toBlob(b => b ? res(b) : rej(new Error('画布导出失败')), fmt, 0.92));
          c.width = 0; c.height = 0;
          const outName = `${stem}_p${pno}.${ext}`;
          if (!firstOut) firstOut = { blob, outName };
          downloadBlob(blob, outName);
          if (indices.length > 1) await new Promise(res => setTimeout(res, 120));
        }
        if (firstOut) offerRelay(firstOut.blob, firstOut.outName);
        st.textContent = `导出完成：共 ${indices.length} 页 (${ext.toUpperCase()} ${scale}x)`;
      } catch (err) {
        st.textContent = '转换失败: ' + err.message;
      } finally {
        if (pdfDoc) {
          try { await pdfDoc.destroy(); } catch {}
        }
        _btn.disabled = false;
      }
    });

    // === 安卓系统「分享菜单」接入 (ACTION_SEND 文本/链接/图片) ===
    window.__onAndroidShare = async function(payload) {
      if (!payload || typeof payload !== 'object') return;
      if (payload.type === 'text' && payload.text) {
        const txt = String(payload.text).trim();
        const urlMatch = txt.match(/https?:\/\/[^\s<>"]+/i);
        const cleanUrl = urlMatch ? urlMatch[0].replace(/[.,;:!?)\]}'"、，。！？）】》”’]+$/, '') : '';
        if (cleanUrl) {
          switchView('text');
          document.getElementById('urlCleanIn').value = cleanUrl;
          document.getElementById('scrapeUrlIn').value = cleanUrl;
          document.getElementById('urlCleanBtn').click();
          document.getElementById('tool-url-jwt').scrollIntoView({ behavior: 'smooth', block: 'center' });
        } else {
          switchView('text');
          document.getElementById('textIn').value = txt;
          document.getElementById('textIn').scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
      } else if (payload.type === 'image' && payload.id && window.LocalBoxAndroid && typeof window.LocalBoxAndroid.readSharedChunk === 'function') {
        try {
          const totalSize = Number(payload.size) || 0;
          const parts = [];
          const CHUNK = 48 * 1024;
          for (let off = 0; off < totalSize; off += CHUNK) {
            const b64 = window.LocalBoxAndroid.readSharedChunk(payload.id, off, Math.min(CHUNK, totalSize - off));
            if (!b64) break;
            const bin = atob(b64);
            const arr = new Uint8Array(bin.length);
            for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
            parts.push(arr);
          }
          window.LocalBoxAndroid.releaseShared(payload.id);
          const blob = new Blob(parts, { type: payload.mime || 'image/png' });
          const fname = payload.name || 'shared-image.png';
          const f = new File([blob], fname, { type: blob.type });
          switchView('img');
          loadWatermarkFile(f);
          offerRelay(blob, fname);
        } catch {}
      } else if (payload.type === 'pdf' && payload.id && window.LocalBoxAndroid && typeof window.LocalBoxAndroid.readSharedChunk === 'function') {
        try {
          const totalSize = Number(payload.size) || 0;
          const parts = [];
          const CHUNK = 48 * 1024;
          for (let off = 0; off < totalSize; off += CHUNK) {
            const b64 = window.LocalBoxAndroid.readSharedChunk(payload.id, off, Math.min(CHUNK, totalSize - off));
            if (!b64) break;
            const bin = atob(b64);
            const arr = new Uint8Array(bin.length);
            for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
            parts.push(arr);
          }
          window.LocalBoxAndroid.releaseShared(payload.id);
          const blob = new Blob(parts, { type: 'application/pdf' });
          const fname = payload.name || 'shared.pdf';
          const f = new File([blob], fname, { type: 'application/pdf' });
          switchView('pdf');
          relayInputs.pdf2Img = f;
          relayInputs.pdfWm = f;
          document.getElementById('pdf2ImgInput').value = '';
          document.getElementById('pdfWmInput').value = '';
          document.getElementById('pdf2ImgStatus').textContent = `已从系统分享载入: ${fname}，可直接转图片或点顶部接力栏。`;
          offerRelay(blob, fname);
        } catch {}
      }
    };


    // === v8.0 后台 Web Worker 调度器（零卡顿哈希与 Diff） ===
    let bgWorker = null;
    let bgTaskSeq = 0;
    const bgPending = new Map();
    function runBgWorker(task, payload, transfer = []) {
      return new Promise((resolve, reject) => {
        if (typeof Worker === 'undefined') { reject(new Error('no worker')); return; }
        if (!bgWorker) {
          try {
            bgWorker = new Worker('./worker.js');
            bgWorker.onmessage = (ev) => {
              const { id, ok, result, error } = ev.data || {};
              const p = bgPending.get(id);
              if (!p) return;
              bgPending.delete(id);
              if (ok) p.resolve(result);
              else p.reject(new Error(error || '后台任务失败'));
            };
            bgWorker.onerror = () => {
              bgPending.forEach(p => p.reject(new Error('worker error')));
              bgPending.clear();
              try { bgWorker.terminate(); } catch {}
              bgWorker = null;
            };
          } catch (err) { reject(err); return; }
        }
        const id = ++bgTaskSeq;
        const timer = setTimeout(() => {
          const p = bgPending.get(id);
          if (p) {
            bgPending.delete(id);
            p.reject(new Error('后台计算超时'));
          }
        }, 30000);
        bgPending.set(id, {
          resolve: (v) => { clearTimeout(timer); resolve(v); },
          reject: (e) => { clearTimeout(timer); reject(e); },
        });
        try {
          bgWorker.postMessage({ id, task, payload }, transfer);
        } catch (err) {
          clearTimeout(timer);
          bgPending.delete(id);
          reject(err);
        }
      });
    }

    // === v8.0 本机 FFmpeg 音视频工坊 ===
    function syncMediaInputs() {
      const op = document.getElementById('mediaOp').value;
      document.getElementById('mediaStart').style.display = 'inline-block';
      document.getElementById('mediaEnd').style.display = op === 'gif' ? 'none' : 'inline-block';
      document.getElementById('mediaAudioFmt').style.display = op === 'audio' ? 'inline-block' : 'none';
      document.getElementById('mediaGifDur').style.display = op === 'gif' ? 'inline-block' : 'none';
      document.getElementById('mediaGifFps').style.display = op === 'gif' ? 'inline-block' : 'none';
      document.getElementById('mediaWidth').style.display = (op === 'gif' || op === 'compress') ? 'inline-block' : 'none';
      document.getElementById('mediaCrf').style.display = op === 'compress' ? 'inline-block' : 'none';
      if (op === 'compress' && document.getElementById('mediaWidth').value === '480') {
        document.getElementById('mediaWidth').value = '0';
      } else if (op === 'gif' && document.getElementById('mediaWidth').value === '0') {
        document.getElementById('mediaWidth').value = '480';
      }
    }
    document.getElementById('mediaOp').addEventListener('change', syncMediaInputs);
    syncMediaInputs();

    document.getElementById('mediaRunBtn').addEventListener('click', async (ev) => {
      const btn = ev.currentTarget;
      const st = document.getElementById('mediaStatus');
      const wrap = document.getElementById('mediaProgWrap');
      const bar = document.getElementById('mediaProgBar');
      const f = relayInputs.media || document.getElementById('mediaInput').files[0];
      if (!serverInfo || !serverInfo.ffmpeg_available) { st.textContent = '未检测到本机 ffmpeg。'; return; }
      if (!f) { st.textContent = '请先选择视频或音频文件。'; return; }
      if (f.size > 100 * 1024 * 1024) { st.textContent = '单文件媒体处理上限 100MB。'; return; }
      if (!ensurePinIfNeeded()) return;
      btn.disabled = true;
      wrap.style.display = 'block';
      bar.style.width = '0%';
      const op = document.getElementById('mediaOp').value;
      const qs = new URLSearchParams({ op });
      const sVal = document.getElementById('mediaStart').value.trim();
      const eVal = document.getElementById('mediaEnd').value.trim();
      if (sVal) qs.set('start', sVal);
      if (op !== 'gif' && eVal) qs.set('end', eVal);
      if (op === 'audio') qs.set('fmt', document.getElementById('mediaAudioFmt').value);
      if (op === 'gif') {
        qs.set('duration', document.getElementById('mediaGifDur').value || '8');
        qs.set('fps', document.getElementById('mediaGifFps').value || '12');
        qs.set('width', document.getElementById('mediaWidth').value || '480');
      }
      if (op === 'compress') {
        qs.set('crf', document.getElementById('mediaCrf').value || '28');
        qs.set('width', document.getElementById('mediaWidth').value || '0');
      }
      st.textContent = '正在上传至本机 FFmpeg 处理...';
      try {
        const res = await xhrUploadWithProgress(
          './api/media?' + qs.toString(),
          { 'X-Filename': encodeURIComponent(f.name), ...apiHeaders('media') },
          f,
          (pct) => {
            bar.style.width = pct + '%';
            st.textContent = pct < 100 ? `正在传输文件 (${pct}%)...` : '本机 FFmpeg 正在转码，请稍候...';
          },
          'blob'
        );
        if (clearPinOn401(res)) { st.textContent = 'PIN 错误，请重试。'; return; }
        if (!res.ok) {
          let errMsg = `处理失败 (${res.status})`;
          try {
            const txt = (res.response && typeof res.response.text === 'function') ? await res.response.text() : '';
            const d = JSON.parse(txt);
            if (d.message) errMsg = d.message;
          } catch {}
          throw new Error(errMsg);
        }
        const outBlob = res.response;
        const rawName = res.getHeader('X-Output-Filename') || ('localbox_' + op + '.bin');
        let outName = rawName;
        try { outName = decodeURIComponent(rawName); } catch {}
        downloadBlob(outBlob, outName);
        st.textContent = `处理完成：已输出 ${outName} (${(outBlob.size / 1024).toFixed(1)} KB)`;
      } catch (err) {
        st.textContent = '处理失败: ' + err.message;
      } finally {
        btn.disabled = false;
        setTimeout(() => { wrap.style.display = 'none'; bar.style.width = '0%'; }, 900);
      }
    });

    // === v8.0 复制 MCP 配置 ===
    document.getElementById('copyMcpBtn').addEventListener('click', async (ev) => {
      const ok = await copyTextSafe(document.getElementById('mcpConfigOut').value);
      ev.currentTarget.textContent = ok ? '已复制' : '失败';
      setTimeout(() => { ev.currentTarget.textContent = '复制 MCP 配置'; }, 1200);
    });


    // === v8.1 跨端共享剪贴板历史（20 条环状记忆） ===
    let clipHistoryCache = [];
    function renderClipHistory(list) {
      clipHistoryCache = Array.isArray(list) ? list : [];
      const wrap = document.getElementById('clipHistWrap');
      const box = document.getElementById('clipHistoryList');
      if (!clipHistoryCache.length) {
        wrap.style.display = 'none';
        box.innerHTML = '';
        return;
      }
      wrap.style.display = 'block';
      box.innerHTML = clipHistoryCache.map((item, idx) => {
        const preview = String(item.text || '').replace(/\s+/g, ' ').slice(0, 72);
        const tstr = item.ts ? new Date(item.ts).toLocaleTimeString() : '';
        return `
          <div class="file-row mono">
            <span title="${esc(item.text || '')}">${esc(preview)}${(item.text || '').length > 72 ? '...' : ''} <span class="muted">(${esc(tstr)})</span></span>
            <div class="meta-left">
              <button class="btn" data-cliphist="copy" data-idx="${idx}">复制</button>
              <button class="btn" data-cliphist="use" data-idx="${idx}">回填</button>
            </div>
          </div>
        `;
      }).join('');
    }
    document.getElementById('clipHistoryList').addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-cliphist]');
      if (!btn) return;
      const item = clipHistoryCache[Number(btn.dataset.idx)];
      if (!item) return;
      if (btn.dataset.cliphist === 'copy') {
        const ok = await copyTextSafe(item.text || '');
        btn.textContent = ok ? '已复制' : '失败';
        setTimeout(() => { btn.textContent = '复制'; }, 1000);
      } else if (btn.dataset.cliphist === 'use') {
        document.getElementById('clipText').value = item.text || '';
        document.getElementById('clipStatus').textContent = '已回填历史记录到编辑框。';
      }
    });
    document.getElementById('clipHistClearBtn').addEventListener('click', async (ev) => {
      const btn = ev.currentTarget;
      const st = document.getElementById('clipStatus');
      if (!serverInfo || !ensurePinIfNeeded()) return;
      btn.disabled = true;
      try {
        const res = await fetch('./api/clip/history', { method: 'DELETE', headers: apiHeaders('clip_clear') });
        if (clearPinOn401(res)) { st.textContent = 'PIN 错误'; return; }
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        renderClipHistory([]);
        st.textContent = '已清空剪贴板历史。';
      } catch (e) { st.textContent = '清空失败: ' + e.message; }
      finally { btn.disabled = false; }
    });

    // === v8.1 纯本地零依赖 ZIP 打包与按需解包 (CRC32 + 原生 Deflate-Raw) ===
    const ZIP_CRC_TABLE = (() => {
      const t = new Uint32Array(256);
      for (let i = 0; i < 256; i++) {
        let c = i;
        for (let k = 0; k < 8; k++) c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
        t[i] = c >>> 0;
      }
      return t;
    })();
    function zipCrc32(bytes) {
      let crc = 0xffffffff;
      for (let i = 0; i < bytes.length; i++) crc = ZIP_CRC_TABLE[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
      return (crc ^ 0xffffffff) >>> 0;
    }
    async function zipStreamTransform(bytes, StreamCtor) {
      const ds = new StreamCtor('deflate-raw');
      const writer = ds.writable.getWriter();
      const reader = ds.readable.getReader();
      const writePromise = (async () => {
        try {
          await writer.write(bytes);
          await writer.close();
        } catch {}
      })();
      const chunks = [];
      let total = 0;
      try {
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          chunks.push(value);
          total += value.length;
        }
      } finally {
        await writePromise;
      }
      const out = new Uint8Array(total);
      let off = 0;
      for (const ch of chunks) { out.set(ch, off); off += ch.length; }
      return out;
    }
    function toDosDateTime(ms) {
      const d = new Date(ms || Date.now());
      const year = Math.max(1980, Math.min(2107, d.getFullYear()));
      const dosTime = ((d.getHours() & 31) << 11) | ((d.getMinutes() & 63) << 5) | ((d.getSeconds() >> 1) & 31);
      const dosDate = (((year - 1980) & 127) << 9) | (((d.getMonth() + 1) & 15) << 5) | (d.getDate() & 31);
      return { dosTime, dosDate };
    }
    function decodeZipEntryName(rawBytes, utf8Flag) {
      if (utf8Flag) return new TextDecoder('utf-8').decode(rawBytes);
      try {
        return new TextDecoder('utf-8', { fatal: true }).decode(rawBytes);
      } catch {
        try {
          return new TextDecoder('gb18030').decode(rawBytes);
        } catch {
          return new TextDecoder('utf-8').decode(rawBytes);
        }
      }
    }
    async function buildZipBlob(files) {
      const enc = new TextEncoder();
      const localParts = [];
      const centralParts = [];
      const usedNames = new Set();
      let offset = 0;
      const canDeflate = typeof CompressionStream === 'function';
      for (const f of files) {
        const raw = new Uint8Array(await f.arrayBuffer());
        let entryName = (f.name || 'file.bin').replace(/^[\\/]+/, '') || 'file.bin';
        if (usedNames.has(entryName.toLowerCase())) {
          const dot = entryName.lastIndexOf('.');
          const stem = dot > 0 ? entryName.slice(0, dot) : entryName;
          const ext = dot > 0 ? entryName.slice(dot) : '';
          let seq = 2;
          while (usedNames.has(`${stem}_${seq}${ext}`.toLowerCase())) seq++;
          entryName = `${stem}_${seq}${ext}`;
        }
        usedNames.add(entryName.toLowerCase());
        const nameBytes = enc.encode(entryName);
        const { dosTime, dosDate } = toDosDateTime(f.lastModified);
        const crc = zipCrc32(raw);
        let method = 0;
        let comp = raw;
        if (canDeflate && raw.length > 64) {
          try {
            const def = await zipStreamTransform(raw, CompressionStream);
            if (def.length < raw.length) { comp = def; method = 8; }
          } catch {}
        }
        const lh = new ArrayBuffer(30);
        const ldv = new DataView(lh);
        ldv.setUint32(0, 0x04034b50, true);
        ldv.setUint16(4, 20, true);
        ldv.setUint16(6, 0x0800, true);
        ldv.setUint16(8, method, true);
        ldv.setUint16(10, dosTime, true);
        ldv.setUint16(12, dosDate, true);
        ldv.setUint32(14, crc, true);
        ldv.setUint32(18, comp.length, true);
        ldv.setUint32(22, raw.length, true);
        ldv.setUint16(26, nameBytes.length, true);
        localParts.push(new Uint8Array(lh), nameBytes, comp);

        const ch = new ArrayBuffer(46);
        const cdv = new DataView(ch);
        cdv.setUint32(0, 0x02014b50, true);
        cdv.setUint16(4, 20, true);
        cdv.setUint16(6, 20, true);
        cdv.setUint16(8, 0x0800, true);
        cdv.setUint16(10, method, true);
        cdv.setUint16(12, dosTime, true);
        cdv.setUint16(14, dosDate, true);
        cdv.setUint32(16, crc, true);
        cdv.setUint32(20, comp.length, true);
        cdv.setUint32(24, raw.length, true);
        cdv.setUint16(28, nameBytes.length, true);
        cdv.setUint32(42, offset, true);
        centralParts.push(new Uint8Array(ch), nameBytes);

        offset += 30 + nameBytes.length + comp.length;
      }
      const cdSize = centralParts.reduce((s, p) => s + p.length, 0);
      const eocd = new ArrayBuffer(22);
      const edv = new DataView(eocd);
      edv.setUint32(0, 0x06054b50, true);
      edv.setUint16(8, files.length, true);
      edv.setUint16(10, files.length, true);
      edv.setUint32(12, cdSize, true);
      edv.setUint32(16, offset, true);
      return new Blob([...localParts, ...centralParts, new Uint8Array(eocd)], { type: 'application/zip' });
    }
    function parseZipEntries(bytes) {
      const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
      let eocdPos = -1;
      const minPos = Math.max(0, bytes.length - 65557);
      for (let i = bytes.length - 22; i >= minPos; i--) {
        if (dv.getUint32(i, true) === 0x06054b50) { eocdPos = i; break; }
      }
      if (eocdPos < 0) throw new Error('不是有效的 ZIP 压缩包');
      const count = dv.getUint16(eocdPos + 10, true);
      const cdOff = dv.getUint32(eocdPos + 16, true);
      if (count === 0xffff || cdOff === 0xffffffff) throw new Error('暂不支持 ZIP64 超大压缩包');
      const entries = [];
      let pos = cdOff;
      for (let i = 0; i < count; i++) {
        if (pos + 46 > bytes.length || dv.getUint32(pos, true) !== 0x02014b50) break;
        const flags = dv.getUint16(pos + 8, true);
        const method = dv.getUint16(pos + 10, true);
        const crc = dv.getUint32(pos + 16, true);
        const compSize = dv.getUint32(pos + 20, true);
        const uncompSize = dv.getUint32(pos + 24, true);
        const nameLen = dv.getUint16(pos + 28, true);
        const extraLen = dv.getUint16(pos + 30, true);
        const cmtLen = dv.getUint16(pos + 32, true);
        const lhOff = dv.getUint32(pos + 42, true);
        if (compSize === 0xffffffff || uncompSize === 0xffffffff || lhOff === 0xffffffff) {
          throw new Error('暂不支持 ZIP64 超大压缩包');
        }
        if (pos + 46 + nameLen > bytes.length) break;
        const name = decodeZipEntryName(bytes.subarray(pos + 46, pos + 46 + nameLen), (flags & 0x0800) !== 0);
        pos += 46 + nameLen + extraLen + cmtLen;
        if (name.endsWith('/') || name.endsWith('\\')) continue;
        entries.push({ name, method, crc, compSize, uncompSize, lhOff, encrypted: (flags & 1) !== 0 });
      }
      return entries;
    }
    let loadedZipBytes = null;
    let loadedZipEntries = [];
    document.getElementById('zipPackBtn').addEventListener('click', async (ev) => {
      const btn = ev.currentTarget;
      const st = document.getElementById('zipBoxStatus');
      const files = Array.from(document.getElementById('zipPackInput').files || []);
      if (!files.length) { st.textContent = '请先选择至少 1 个待打包文件。'; return; }
      const total = files.reduce((s, f) => s + f.size, 0);
      if (total > 120 * 1024 * 1024) { st.textContent = '本地打包总大小上限 120MB。'; return; }
      btn.disabled = true;
      st.textContent = `正在本地压缩打包 ${files.length} 个文件...`;
      try {
        const blob = await buildZipBlob(files);
        downloadBlob(blob, `localbox-pack-${Date.now()}.zip`);
        st.textContent = `打包完成：共 ${files.length} 个文件 (${(blob.size / 1024).toFixed(1)} KB)`;
      } catch (err) { st.textContent = '打包失败: ' + err.message; }
      finally { btn.disabled = false; }
    });
    document.getElementById('zipUnpackInput').addEventListener('change', async (e) => {
      const f = e.target.files[0];
      e.target.value = '';
      const st = document.getElementById('zipBoxStatus');
      const box = document.getElementById('zipEntryList');
      if (!f) return;
      if (f.size > 120 * 1024 * 1024) { st.textContent = '单次解包 ZIP 上限 120MB。'; return; }
      try {
        loadedZipBytes = new Uint8Array(await f.arrayBuffer());
        loadedZipEntries = parseZipEntries(loadedZipBytes);
        st.textContent = `已解析 ${f.name}：共 ${loadedZipEntries.length} 个文件，点击任意条目按需提取。`;
        box.innerHTML = loadedZipEntries.map((ent, idx) => `
          <div class="file-row mono">
            <span>${esc(ent.name)} <span class="muted">(${(ent.uncompSize / 1024).toFixed(1)} KB${ent.encrypted ? ' · 加密' : ''})</span></span>
            <button class="btn" data-zipext="${idx}" ${ent.encrypted ? 'disabled' : ''}>提取</button>
          </div>
        `).join('') || '<div class="mono muted">该 ZIP 内没有可提取的文件。</div>';
      } catch (err) {
        loadedZipBytes = null; loadedZipEntries = []; box.innerHTML = '';
        st.textContent = '解析失败: ' + err.message;
      }
    });
    document.getElementById('zipEntryList').addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-zipext]');
      if (!btn || btn.disabled || !loadedZipBytes) return;
      const ent = loadedZipEntries[Number(btn.dataset.zipext)];
      const st = document.getElementById('zipBoxStatus');
      if (!ent) return;
      btn.disabled = true;
      try {
        const dv = new DataView(loadedZipBytes.buffer, loadedZipBytes.byteOffset, loadedZipBytes.byteLength);
        if (ent.lhOff + 30 > loadedZipBytes.length || dv.getUint32(ent.lhOff, true) !== 0x04034b50) throw new Error('压缩条目头损坏');
        const nLen = dv.getUint16(ent.lhOff + 26, true);
        const eLen = dv.getUint16(ent.lhOff + 28, true);
        const dataStart = ent.lhOff + 30 + nLen + eLen;
        if (dataStart + ent.compSize > loadedZipBytes.length) throw new Error('压缩包数据截断或已损坏');
        const compSlice = loadedZipBytes.subarray(dataStart, dataStart + ent.compSize);
        let outBytes;
        if (ent.method === 0) {
          outBytes = compSlice;
        } else if (ent.method === 8) {
          if (typeof DecompressionStream !== 'function') throw new Error('当前浏览器不支持原生 Deflate 解压');
          outBytes = await zipStreamTransform(compSlice, DecompressionStream);
        } else {
          throw new Error(`不支持的压缩算法 (${ent.method})`);
        }
        if (zipCrc32(outBytes) !== ent.crc) throw new Error('文件 CRC32 校验失败，压缩包可能已损坏');
        const baseName = ent.name.split(/[\\/]/).pop() || 'extracted.bin';
        const lowName = baseName.toLowerCase();
        const mime = lowName.endsWith('.pdf') ? 'application/pdf'
          : (lowName.endsWith('.png') ? 'image/png'
          : ((lowName.endsWith('.jpg') || lowName.endsWith('.jpeg')) ? 'image/jpeg'
          : (lowName.endsWith('.webp') ? 'image/webp'
          : (lowName.endsWith('.gif') ? 'image/gif'
          : (lowName.endsWith('.mp4') ? 'video/mp4'
          : (lowName.endsWith('.mp3') ? 'audio/mpeg'
          : (lowName.endsWith('.wav') ? 'audio/wav'
          : (lowName.endsWith('.m4a') ? 'audio/mp4'
          : ((lowName.endsWith('.txt') || lowName.endsWith('.md')) ? 'text/plain;charset=utf-8'
          : (lowName.endsWith('.json') ? 'application/json' : 'application/octet-stream'))))))))));
        const blob = new Blob([outBytes], { type: mime });
        downloadBlob(blob, baseName);
        st.textContent = `已提取: ${baseName} (${(outBytes.length / 1024).toFixed(1)} KB)`;
      } catch (err) { st.textContent = '提取失败: ' + err.message; }
      finally { btn.disabled = false; }
    });

    if (!window.LocalBoxAndroid && window.isSecureContext && 'serviceWorker' in navigator) {
      navigator.serviceWorker.register('./sw.js').then(() => {
        navigator.serviceWorker.ready.then((reg) => {
          if (navigator.onLine && reg.active) {
            reg.active.postMessage({ type: 'CACHE_VENDORS' });
          }
        }).catch(() => {});
      }).catch(() => {});
    }