(() => {
  'use strict';
  const panel = document.querySelector('[data-player-research]');
  if (!panel) return;
  const library = panel.dataset.mode === 'channels';
  const refresh = panel.querySelector('.research-refresh');
  const status = panel.querySelector('.research-meta');
  let snapshot, filter = 'all', limit = 12, timer, requested = false;
  const date = value => value ? new Intl.DateTimeFormat('ko-KR', {timeZone:'Asia/Seoul', month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}).format(new Date(value)) : '미수집';
  const el = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text !== undefined) node.textContent = text; return node; };
  const external = (text, url) => { const a = el('a', '', text); a.href = url; a.target = '_blank'; a.rel = 'noopener noreferrer'; return a; };
  const bp = value => value === null || value === undefined ? '가격 미확인' : new Intl.NumberFormat('ko-KR',{maximumFractionDigits:3}).format(value/1e8)+'억 BP';
  function channelStates() {
    const box = panel.querySelector('.research-channel-status'); box.replaceChildren();
    for (const channel of snapshot.channels) {
      const line = el('div', 'research-channel');
      if (channel.avatar) {const image = el('img'); image.src = channel.avatar; image.alt = ''; image.loading = 'lazy'; image.addEventListener('error',()=>image.hidden=true); line.append(image);}
      const copy = el('div'); copy.append(external(channel.name, channel.url));
      copy.append(el('small','', `${channel.videos.length}개 · ${date(channel.checked_at)}`));
      const newest = channel.videos[0];
      if (newest) copy.append(el('small','',`최신 영상 ${date(newest.published_at)}`));
      line.append(copy,el('span',channel.status==='ok'?'channel-ok':'channel-pending',channel.status==='ok'?'수집 완료':channel.status==='failed'?'조회 실패':'미수집'));
      box.append(line);
    }
  }
  function evidenceItem(item, risk=false) {
    const li = el('li', risk?'research-risk':'');
    const type = {trait:'공식 특성 상향',notice:'공식 공지',quote:'시세 발언',caption:'공개 영상 자막',ai_video:'AI 영상분석',video:'영상 제목·설명'}[item.kind] || '근거';
    li.append(el('span','evidence-kind',type+' · '+item.scope),external(item.label,item.url),el('p','',item.explanation));
    return li;
  }
  function candidate(card) {
    const article = el('article','research-card');
    const top = el('div','research-card-top');
    const identity = el('a','research-player');
    // Name-only evidence links to name search rather than implying a particular season.
    identity.href = card.season==='시즌 미확인' ? '/datacenter/players?name='+encodeURIComponent(card.name) : '/datacenter/players/'+card.spid+'?strong=1';
    if (card.photo_url) {const image=el('img');image.src=card.photo_url;image.alt='';image.loading='lazy';image.addEventListener('error',()=>image.hidden=true);identity.append(image);}
    const copy=el('div');copy.append(el('small','',card.season),el('h3','',card.name),el('span','research-player-price',card.season==='시즌 미확인'?'시즌을 확인한 뒤 판단하세요':'1강 기준 · '+bp(card.price)));
    identity.append(copy);top.append(identity,el('span','research-signal',card.signal));article.append(top);
    const tags=el('div','research-tags');for(const trait of card.traits)tags.append(el('span','',trait));
    tags.append(el('span','',`근거 ${card.source_count}개`),el('span','',`관심 점수 ${card.score}`));article.append(tags);
    const list=el('ul','research-evidence');card.evidence.slice(0,2).forEach(item=>list.append(evidenceItem(item)));article.append(list);
    if(card.risks.length || card.evidence.length>2){const details=el('details','research-more');details.append(el('summary','',card.risks.length ? `반대 근거 ${card.risks.length}개 · 전체 자료 보기` : '전체 근거 보기'));const rest=el('ul','research-evidence');card.evidence.slice(2).forEach(item=>rest.append(evidenceItem(item)));card.risks.forEach(item=>rest.append(evidenceItem(item,true)));details.append(rest);article.append(details);}
    article.append(el('p','research-latest','최근 근거 '+date(card.latest_source)));return article;
  }
  function renderCandidates() {
    const box=panel.querySelector('.research-candidates');box.replaceChildren();
    let cards=snapshot.report.players;
    if(filter==='trait')cards=cards.filter(c=>c.evidence.some(e=>e.kind==='trait'));
    if(filter==='creator')cards=cards.filter(c=>c.evidence.some(e=>['quote','caption','ai_video','video'].includes(e.kind)&&e.scope.startsWith('선수')));
    if(filter==='notice')cards=cards.filter(c=>c.evidence.some(e=>e.kind==='notice'||e.kind==='trait'));
    cards.slice(0,limit).forEach(card=>box.append(candidate(card)));
    panel.querySelector('.research-candidates-more').hidden=cards.length<=limit;
    if(!cards.length)box.append(el('p','research-empty','현재 필터에 해당하는 최근 상승 근거가 없습니다. 최신 자료를 갱신하거나 다른 근거를 선택하세요.'));
    const current=panel.querySelector('.research-current');current.replaceChildren();
    if(panel.dataset.playerId){const found=snapshot.report.players.find(c=>String(c.spid)===panel.dataset.playerId);if(found){current.append(el('p','',`현재 선수는 관심 점수 ${found.score}점 · ${found.source_count}개 근거가 있습니다.`));}else current.append(el('p','','현재 선수에 직접 연결되는 최근 상승 근거가 충분하지 않습니다. 아래는 다른 관심 후보입니다.'));}
    panel.querySelector('.research-score-rule').textContent=snapshot.report.method || '';
  }
  function renderLibrary() {
    const select=panel.querySelector('.creator-channel-filter');
    if(select.options.length===1)for(const c of snapshot.channels){const option=el('option','',c.name);option.value=c.code;select.append(option);}
    const all=snapshot.channels.filter(c=>!select.value||c.code===select.value).flatMap(c=>c.videos).sort((a,b)=>b.published_at.localeCompare(a.published_at));
    const grid=panel.querySelector('.creator-video-grid');grid.replaceChildren();
    for(const video of all.slice(0,limit)){
      const card=el('article','creator-video');const a=external('',video.url);
      const img=el('img');img.src=video.thumbnail;img.alt='';img.loading='lazy';a.append(img);card.append(a);
      card.append(el('small','',video.channel_name+' · '+date(video.published_at)),external(video.title,video.url),el('span','creator-caption-status',video.caption_status==='available'?'공개 자막 확인':video.caption_status==='not_checked'?'제목·설명 수집':'자막 미확보 · 제목·설명 수집'));
      if(video.analysis_status==='complete'){
        const details=el('details','creator-analysis');details.append(el('summary','',`AI 영상분석 · 평가 ${video.statements?.length||0}개`));
        for(const statement of video.statements||[]){const line=el('p');line.append(external(`${statement.name} · ${statement.sentiment==='positive'?'긍정':statement.sentiment==='negative'?'부정':'중립'} · ${Math.floor(statement.time_sec/60)}:${String(statement.time_sec%60).padStart(2,'0')}`,video.url+'&t='+statement.time_sec),el('span','',statement.summary));details.append(line);}
        if(!video.statements?.length)details.append(el('p','','이 영상에서 점수에 반영할 선수·특성 평가를 찾지 못했습니다.'));card.append(details);
      }
      if(video.description){const clean=video.description.split('\n').filter(s=>!(/광고|제휴|문의|@|https?:/.test(s))).join(' ').slice(0,130);if(clean)card.append(el('p','',clean));}grid.append(card);
    }
    if(!all.length)grid.append(el('p','research-empty','아직 수집된 영상이 없습니다. 최신 자료 갱신을 눌러 주세요.'));
    panel.querySelector('.creator-more').hidden=all.length<=limit;
  }
  function render() {
    const state=snapshot.status||{};const running=state.status==='running';refresh.disabled=running;
    status.textContent=`${snapshot.report.lookback_days}일 근거 분석 · ${snapshot.report.channel_count}개 채널 · 영상 ${snapshot.report.video_count}개 · 분석 ${date(snapshot.report.generated_at)}`;
    if(running)status.textContent+=` · 갱신 중 (${state.completed?.length||0}/20)`;
    if(state.errors?.length)status.textContent+=` · 조회 실패 ${state.errors.length}개 (기존 자료 유지)`;
    if(snapshot.stale)status.textContent+=' · 최신 갱신 필요';
    channelStates();if(library)renderLibrary();else renderCandidates();
  }
  async function load() {
    clearTimeout(timer);
    try {
      const response=await fetch('/datacenter/api/player-research',{cache:'no-store'});
      if(!response.ok)throw new Error();snapshot=await response.json();render();
      if(snapshot.status?.status==='running')timer=setTimeout(load,8000);
      else if(snapshot.stale&&!requested){requested=true;await update();}
    }catch(_){status.textContent='분석 자료를 불러오지 못했습니다. 최신 자료 갱신으로 다시 시도해 주세요.';refresh.disabled=false;}
  }
  async function update() {
    refresh.disabled=true;status.textContent='최신 공지·채널·특성 정보를 수집하고 있습니다…';
    try {const response=await fetch('/datacenter/api/player-research/refresh',{method:'POST'});if(!response.ok)throw new Error();timer=setTimeout(load,1000);}
    catch(_){status.textContent='갱신을 시작하지 못했습니다. 잠시 후 다시 시도해 주세요.';refresh.disabled=false;}
  }
  refresh.addEventListener('click',()=>{requested=true;update();});
  panel.querySelectorAll('[data-filter]').forEach(button=>button.addEventListener('click',()=>{filter=button.dataset.filter;limit=12;panel.querySelectorAll('[data-filter]').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));if(snapshot)renderCandidates();}));
  if(!library)panel.querySelector('.research-candidates-more').addEventListener('click',()=>{limit+=12;renderCandidates();});
  if(library){panel.querySelector('.creator-channel-filter').addEventListener('change',()=>{limit=12;renderLibrary();});panel.querySelector('.creator-more').addEventListener('click',()=>{limit+=12;renderLibrary();});}
  load();
})();
