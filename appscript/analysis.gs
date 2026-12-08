
// ══════════════════════════════════════════════════════════════
// PHÂN TÍCH TRƯA "WORLD IN FOCUS": chủ đề đang hot trên Google (quốc tế) → gom các bài liên quan
// → AI viết kịch bản phân tích ~2 phút bằng tiếng Anh (chỉ dùng dữ kiện trong bài nguồn)
// → GitHub dựng video (ảnh nền, emoji chuyển động, lời đọc) và đăng; nguồn để ở bình luận đầu
// ══════════════════════════════════════════════════════════════
function ANALYSIS_NOW() { _analysisRun(true); }
function ANALYSIS_PREVIEW() { _analysisRun(false); }

function _analysisRun(publish) {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(20000)) { _log('WARN', 'Phân tích: đang có tiến trình khác chạy - bỏ qua'); return; }
  let msg = '';
  try {
    _initSheets();
    if (publish && CFG.ANALYSIS_ENABLED === false) { _log('INFO', 'Phân tích trưa đang tắt'); return; }
    msg = _makeAnalysis(publish);
  } catch (e) {
    msg = '❌ Phân tích lỗi: ' + e.message;
    _log('ERROR', 'Phân tích: ' + e.message);
    _sendAlert('❌ Lỗi video phân tích', e.message);
  } finally { lock.releaseLock(); }
  try { _alert(msg); } catch (e) {}
  return msg;
}

// Các chủ đề đang được tìm nhiều (Google Trends RSS, nhiều quốc gia)
function _analysisTrends() {
  const out = [], seen = {};
  (CFG.ANALYSIS_GEOS || 'US,GB,CA,AU,IN').split(',').map(x => x.trim()).filter(Boolean).forEach(geo => {
    try {
      const r = _httpGet('https://trends.google.com/trending/rss?geo=' + geo, 'application/rss+xml,text/xml,*/*');
      if (!r || r.getResponseCode() !== 200) return;
      const doc = XmlService.parse(r.getContentText());
      const ht = XmlService.getNamespace('ht', 'https://trends.google.com/trending/rss');
      doc.getRootElement().getChild('channel').getChildren('item').forEach(it => {
        const title = String(it.getChildText('title') || '').trim();
        if (!title) return;
        const key = title.toLowerCase();
        const news = it.getChildren('news_item', ht).map(n => ({
          title: _decodeEnt(n.getChildText('news_item_title', ht) || ''),
          url: n.getChildText('news_item_url', ht) || '',
          source: n.getChildText('news_item_source', ht) || '',
          image: n.getChildText('news_item_picture', ht) || '',
        })).filter(n => n.url);
        const traffic = parseInt(String(it.getChildText('approx_traffic', ht) || '0').replace(/[^0-9]/g, ''), 10) || 0;
        if (seen[key]) { seen[key].geos.push(geo); seen[key].traffic += traffic; seen[key].news = seen[key].news.concat(news); return; }
        const o = { topic: title, traffic: traffic, geos: [geo], news: news };
        seen[key] = o; out.push(o);
      });
    } catch (e) { _log('WARN', 'Trends ' + geo + ' lỗi: ' + String(e.message).substring(0, 80)); }
  });
  return out.sort((a, b) => (b.geos.length - a.geos.length) || (b.traffic - a.traffic));
}

// AI chọn chủ đề có giá trị tin tức nhất (bỏ thể thao, giải trí, tin đời tư, tội phạm cá nhân)
function _analysisPickTopics(trends) {
  const props = PropertiesService.getScriptProperties();
  let recent = [];
  try { recent = JSON.parse(props.getProperty('ANALYSIS_RECENT') || '[]'); } catch (e) {}
  const list = trends.slice(0, 45).map((t, i) => i + '. ' + t.topic + ' [' + t.geos.join('/') + '] — ' +
    t.news.slice(0, 2).map(n => n.title).join(' | ').substring(0, 220)).join('\n');
  const prompt =
    'You are the editor of a serious but lively English-language world-news page.\n' +
    'Below are topics people are searching for on Google right now, with headlines.\n' +
    'Pick up to 3 topics (best first) that make a strong 2-minute explainer on world affairs, economy, ' +
    'geopolitics, technology, science, climate or major public-interest events.\n' +
    'EXCLUDE: sports results, celebrities, entertainment, lottery, weather of a single city, private persons, ' +
    'single crimes/accidents, deaths of individuals, anything graphic, and vague one-word trends you cannot tie to one clear news story.\n' +
    'The query must name the specific story (people/places/organisations), e.g. "Spain election Vox coalition".\n' +
    'Avoid topics too similar to these recent ones: ' + (recent.join('; ') || '(none)') + '\n\n' + list +
    '\n\nReturn ONLY JSON: {"picks":[{"i":<index>,"query":"<short English Google News search query>","why":"<8 words>"}]}';
  try {
    const raw = _groq(prompt, 1200, 0.2);
    const o = JSON.parse((String(raw).match(/\{[\s\S]*\}/) || ['{}'])[0]);
    return (o.picks || []).filter(p => trends[p.i]).map(p => Object.assign({}, trends[p.i], { query: p.query || trends[p.i].topic }));
  } catch (e) {
    _log('WARN', 'Phân tích: AI chọn chủ đề lỗi, dùng chủ đề đầu bảng: ' + e.message);
    return trends.slice(0, 3).map(t => Object.assign({}, t, { query: t.topic }));
  }
}

// Gom 3–6 bài báo có nội dung đầy đủ cho một chủ đề (tải song song bằng fetchAll)
function _analysisSources(t, deadline) {
  const cand = [], seenUrl = {};
  const push = c => { if (c.url && !seenUrl[c.url] && /^https?:\/\//.test(c.url) && !_isGNews(c.url) && !_hostBlocked(c.url)) { seenUrl[c.url] = 1; cand.push(c); } };
  t.news.slice(0, 8).forEach(push);
  try {   // Bing News RSS: có link bài gốc trực tiếp
    const r = _httpGet('https://www.bing.com/news/search?format=rss&q=' + encodeURIComponent(t.query), 'application/rss+xml,text/xml,*/*');
    if (r && r.getResponseCode() === 200) {
      const re = /<item>([\s\S]*?)<\/item>/g; let m;
      const xml = r.getContentText();
      while ((m = re.exec(xml)) && cand.length < 22) {
        const l = _decodeEnt((m[1].match(/<link>([\s\S]*?)<\/link>/) || [])[1] || '');
        const u = (l.match(/[?&]url=([^&]+)/) || [])[1];
        let real = ''; try { real = u ? decodeURIComponent(u) : l; } catch (e) {}
        const src = _decodeEnt((m[1].match(/<News:Source>([\s\S]*?)<\/News:Source>/i) || [])[1] || '');
        const img = _decodeEnt((m[1].match(/<News:Image>([\s\S]*?)<\/News:Image>/i) || [])[1] || '');
        push({ title: _decodeEnt((m[1].match(/<title>([\s\S]*?)<\/title>/) || [])[1] || ''), url: real, source: src, image: img });
      }
    }
  } catch (e) { _log('WARN', 'Phân tích: Bing News lỗi ' + String(e.message).substring(0, 60)); }
  const ua = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36';
  const reqs = cand.map(c => ({ url: c.url, muteHttpExceptions: true, followRedirects: true,
    headers: { 'User-Agent': ua, Accept: 'text/html,application/xhtml+xml,*/*', 'Accept-Language': 'en-US,en;q=0.9' } }));
  let res = [];
  try { res = UrlFetchApp.fetchAll(reqs); } catch (e) {
    res = reqs.map(q => { try { return UrlFetchApp.fetch(q.url, q); } catch (x) { return null; } });
  }
  const out = [], hosts = {};
  res.forEach((r, i) => {
    if (!r || out.length >= 6 || r.getResponseCode() !== 200) return;
    const c = cand[i], host = String(c.url).replace(/^https?:\/\//, '').split('/')[0].replace(/^www\./, '');
    if (hosts[host]) return;
    let html = ''; try { html = r.getContentText().substring(0, 400000); } catch (e) { return; }
    const body = String(_articleText(html) || '').trim();
    if (body.length < 600) return;
    let img = ''; try { img = (_articleImages(html, c.url) || [])[0] || ''; } catch (e) {}
    hosts[host] = 1;
    out.push({ name: (c.source || host).substring(0, 60), url: c.url, title: c.title, text: body.substring(0, 3200), image: img || c.image || '' });
  });
  return out;
}

function _analysisPrompt(t, src, fix) {
  return 'Write the script for a ~2-minute vertical explainer video (series "World in Focus") on this trending topic: "' +
    t.topic + '".\n\nSTRICT RULES:\n' +
    '- Use ONLY facts, numbers, names, quotes and dates found in the SOURCES below. Never invent or guess. ' +
    'If sources disagree, say so. Attribute claims ("according to Reuters", "officials told the BBC").\n' +
    '- Neutral and fair: no opinions of your own, no loaded words, present each side as the sources do.\n' +
    '- Analysis = explain what happened, the background, why it matters and what to watch next — all drawn from the sources.\n' +
    '- Spoken, vivid, conversational English; short sentences; no emoji or hashtags inside "say".\n' +
    '- Total spoken words (hook + parts + outro) 300-340 (about 2 minutes). 7 to 8 parts, each "say" 2-3 sentences.\n' +
    '- hook.say: 1-2 sentences that open a curiosity gap and state the stakes (true, not clickbait).\n' +
    '- title: a gripping, accurate headline (55-90 characters) that names the issue AND its stakes, e.g. "Spain\'s Far-Right Breakthrough: What a Vox Coalition Means for Europe" or "Why a New Covid Variant Has Scientists Watching Closely". Concrete nouns, no vague words, no clickbait or exaggeration.\n' +
    '- show: on-screen headline for that part, max 8 words, wrap 1-2 key words in *asterisks* to highlight.\n' +
    '- label: 1-3 words (e.g. WHAT HAPPENED, THE BACKSTORY, THE NUMBERS, WHO SAYS WHAT, WHY IT MATTERS, WHAT\'S NEXT).\n' +
    '- emoji: 1-3 fitting emoji per part (fun but tasteful; none for tragedy).\n' +
    '- img: index (0-' + Math.max(0, src.length - 1) + ') of the source whose photo best fits that part.\n' +
    '- outro.say: one fair open question to the viewer + "Sources are in the first comment."\n' +
    '- caption: 1-2 sentence takeaway + 4-6 relevant hashtags (topic, places, people, #WorldNews #WorldInFocus).\n' +
    (fix ? '- Your previous draft contained details NOT in the sources: ' + fix + '. Remove them.\n' : '') +
    '\nReturn ONLY JSON: {"title":"","topic":"<2-5 words>","hook":{"say":"","show":"","emoji":[]},' +
    '"parts":[{"label":"","say":"","show":"","emoji":[],"img":0}],"outro":{"say":"","show":"","emoji":[]},"caption":""}\n\nSOURCES:\n' +
    src.map((s, i) => '[' + i + '] ' + s.name + ' — ' + s.title + '\n' + s.text).join('\n\n');
}

function _makeAnalysis(publish) {
  const T0 = Date.now(), deadline = T0 + 250000;
  const trends = _analysisTrends();
  if (!trends.length) throw new Error('không đọc được Google Trends');
  const picks = _analysisPickTopics(trends);
  let topic = null, src = [];
  for (let i = 0; i < picks.length && Date.now() < deadline - 90000; i++) {
    src = _analysisSources(picks[i], deadline);
    _log('INFO', 'Phân tích: chủ đề "' + picks[i].topic + '" có ' + src.length + ' bài nguồn');
    if (src.length >= 3) { topic = picks[i]; break; }
  }
  if (!topic) throw new Error('không chủ đề nào đủ 3 bài nguồn');
  const srcText = src.map(s => s.title + ' ' + s.text).join('\n');
  let sc = null, fix = '';
  for (let k = 0; k < 2; k++) {
    const raw = _groq(_analysisPrompt(topic, src, fix), 4000, 0.5);
    sc = JSON.parse((String(raw).match(/\{[\s\S]*\}/) || ['{}'])[0]);
    const spoken = [sc.title, sc.hook && sc.hook.say, sc.hook && sc.hook.show]
      .concat((sc.parts || []).map(p => p.say + ' ' + p.show)).concat([sc.outro && sc.outro.say]).join(' ');
    const bad = _unsupportedNumbers(spoken, srcText);
    if (!bad.length) { fix = ''; break; }
    fix = bad.join(', ');
    _log('WARN', 'Phân tích: kịch bản có số không có trong nguồn (' + fix + ') → viết lại');
  }
  if (fix) {   // vẫn còn số lạ: bỏ các đoạn chứa số đó
    sc.parts = (sc.parts || []).filter(p => !_unsupportedNumbers(p.say + ' ' + p.show, srcText).length);
  }
  if (!sc || !sc.hook || !(sc.parts || []).length || (sc.parts || []).length < 4) throw new Error('kịch bản AI không hợp lệ');
  sc.images = src.filter(s => s.image).map(s => ({ url: s.image, credit: s.name, page: s.url }));
  const imgIdx = {}; let n = 0;
  src.forEach((s, i) => { if (s.image) imgIdx[i] = n++; });
  sc.parts.forEach(p => { p.img = imgIdx.hasOwnProperty(p.img) ? imgIdx[p.img] : undefined; });
  sc.hook.img = 0;
  sc.sources = src.map(s => ({ name: s.name, url: s.url }));
  const words = [sc.hook.say].concat(sc.parts.map(p => p.say)).concat([sc.outro && sc.outro.say]).join(' ').split(/\s+/).length;

  const job = 'an_' + Utilities.formatDate(new Date(), CFG.TZ, 'yyyyMMdd_HHmm');
  const props = PropertiesService.getScriptProperties();
  if (!CFG.GH_REPO || !props.getProperty('GH_TOKEN')) throw new Error('Chưa cài GitHub');
  const r = UrlFetchApp.fetch('https://api.github.com/repos/' + CFG.GH_REPO + '/dispatches', {
    method: 'post', muteHttpExceptions: true, contentType: 'application/json',
    headers: { Authorization: 'Bearer ' + props.getProperty('GH_TOKEN'), Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28' },
    payload: JSON.stringify({ event_type: 'make_analysis', client_payload: {
      job: job, script: JSON.stringify(sc), page_id: CFG.PAGE_ID, token_secret: 'FB_PAGE_TOKEN_WORLD',
      music_folder_id: _pubMusic(), preview: publish ? '' : '1',
      voice: CFG.ANALYSIS_VOICE || 'en-US-AndrewNeural', rate: CFG.ANALYSIS_RATE || '+0%' } }),
  });
  if (r.getResponseCode() !== 204) throw new Error('GitHub từ chối lệnh dựng (HTTP ' + r.getResponseCode() + ') ' + r.getContentText().substring(0, 120));
  if (publish) {
    let recent = [];
    try { recent = JSON.parse(props.getProperty('ANALYSIS_RECENT') || '[]'); } catch (e) {}
    recent.unshift(topic.topic); props.setProperty('ANALYSIS_RECENT', JSON.stringify(recent.slice(0, 12)));
  }
  try {
    _appendObj(SH.REELS, { created_at: new Date().toISOString(), job: job, post_id: 'analysis', title: sc.title,
      status: publish ? 'rendering' : 'preview', note: 'Phân tích trưa: ' + topic.topic + ' (' + src.length + ' nguồn, ' + words + ' từ)' });
  } catch (e) {}
  const m = (publish ? '🧠 Đã gửi lệnh dựng & đăng' : '👁 Đã gửi lệnh dựng xem trước') + ' video phân tích "' + sc.title +
    '" — chủ đề: ' + topic.topic + ', ' + src.length + ' nguồn, ' + words + ' từ (~' + Math.round(words / 2.6) + ' giây), job ' + job +
    '. Xem tiến độ: https://github.com/' + CFG.GH_REPO + '/actions';
  _log('INFO', m);
  return m;
}
