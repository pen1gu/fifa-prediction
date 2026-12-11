(() => {
  'use strict';
  const ns = 'http://www.w3.org/2000/svg';
  const bp = value => {
    let left = Math.round(value);
    const parts = [];
    for (const [unit, label] of [[1e12, '조'], [1e8, '억'], [1e4, '만'], [1, '']]) {
      const count = Math.floor(left / unit); left %= unit;
      if (count) parts.push(new Intl.NumberFormat('ko-KR').format(count) + label);
    }
    return (parts.join(' ') || '0') + ' BP';
  };
  document.querySelectorAll('[data-chart]').forEach(chart => {
    const points = JSON.parse(chart.querySelector('.sparkline-data').textContent);
    const svg = chart.querySelector('svg');
    const output = chart.querySelector('output');
    const low = Math.min(...points.map(p => p.value));
    const high = Math.max(...points.map(p => p.value));
    const span = high - low || high * 0.1 || 1;
    const coords = points.map((p, i) => [6 + i * 288 / (points.length - 1), 78 - ((p.value - low) / span) * 64]);
    function shape(tag, attrs) {
      const element = document.createElementNS(ns, tag);
      Object.entries(attrs).forEach(([key, value]) => element.setAttribute(key, value));
      svg.append(element); return element;
    }
    chart.classList.toggle('is-rising', points.at(-1).value > points[0].value);
    shape('line', {x1: 6, x2: 294, y1: 82, y2: 82, stroke: '#e8eeea', 'stroke-width': 1});
    shape('polyline', {points: coords.map(p => p.join(',')).join(' '), fill: 'none', stroke: 'currentColor', 'stroke-width': 2.4, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'vector-effect': 'non-scaling-stroke'});
    const dot = shape('circle', {r: 3, fill: 'white', stroke: 'currentColor', 'stroke-width': 2});
    let index = points.length - 1;
    function select(next) {
      index = Math.max(0, Math.min(points.length - 1, next));
      dot.setAttribute('cx', coords[index][0]); dot.setAttribute('cy', coords[index][1]);
      output.textContent = `${points[index].label} · ${bp(points[index].value)}`;
    }
    chart.tabIndex = 0;
    chart.setAttribute('aria-label', svg.getAttribute('aria-label') + ' · 좌우 방향키로 관측값 확인');
    chart.addEventListener('pointermove', event => {
      const rect = svg.getBoundingClientRect();
      select(Math.round(((event.clientX - rect.left) / rect.width * 300 - 6) / 288 * (points.length - 1)));
    });
    chart.addEventListener('pointerleave', () => select(points.length - 1));
    chart.addEventListener('keydown', event => {
      if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        event.preventDefault(); select(index + (event.key === 'ArrowLeft' ? -1 : 1));
      }
    });
    select(index);
  });

  const form = document.getElementById('funding-form');
  if (!form) return;
  const results = document.getElementById('product-results');
  const summary = document.getElementById('funding-summary');
  const source = document.getElementById('product-source');
  const button = form.querySelector('button');
  // Build text nodes for every external shop field; no HTML from the shop is inserted.
  function el(tag, cls, text) {
    const node = document.createElement(tag); if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text; return node;
  }
  function link(text, url) {
    const node = el('a', '', text); node.href = url; node.target = '_blank'; node.rel = 'noopener noreferrer'; return node;
  }
  function metric(label, value, cls) {
    const node = el('div', cls); node.append(el('span', '', label), el('strong', '', value)); summary.append(node);
  }
  let busy = false;
  async function recommend() {
    if (busy || !form.reportValidity()) return;
    busy = true; button.disabled = true; results.setAttribute('aria-busy', 'true');
    results.replaceChildren(el('p', 'funding-empty', '공식 판매 상품을 확인하고 있습니다…'));
    source.replaceChildren();
    const cards = [...document.querySelectorAll('.purchase-row[data-name]')].map(row => ({
      name: row.dataset.name, season: row.dataset.season, strong: Number(row.dataset.strong),
      price: row.dataset.price ? Number(row.dataset.price) : null,
      held: row.querySelector('input[name="held"]')?.checked ?? (row.dataset.held === 'true')
    }));
    const fc = document.getElementById('fc-budget').value;
    try {
      const response = await fetch('/datacenter/api/squad-products', {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify({cards, owned_bp: Math.round(Number(document.getElementById('owned-bp').value || 0) * 100000000), fc_budget: fc === '' ? null : Number(fc), fallback_bp_per_fc: Number(document.getElementById('bp-multiplier').value)})});
      const data = await response.json();
      if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '입력값을 확인해 주세요.');
      summary.replaceChildren();
      metric(`구매 대상 ${data.needed_count}명`, (data.complete_prices ? '' : '확인된 가격 ') + bp(data.target_bp));
      metric('현재 보유 BP', bp(Number(document.getElementById('owned-bp').value || 0) * 100000000));
      metric('추가로 필요한 BP', data.shortage_bp === null ? '일부 가격 미확인' : bp(data.shortage_bp), 'shortage');
      results.replaceChildren();
      if (data.combination) {
        const combo = data.combination;
        const panel = el('article', 'funding-combination');
        panel.append(el('span', 'product-kind', combo.covers_shortage ? '예상 BP 기준 · 최소 FC 조합' : '한도 내 · BP 충당 조합'),
          el('h3', '', 'FC 상품 조합'),
          el('strong', 'combo-expected', '예상 ' + bp(combo.expected_bp)),
          el('p', '', '합계 ' + new Intl.NumberFormat('ko-KR').format(combo.total_fc) + ' FC · ' + (combo.covers_shortage ? '추정값 기준 부족 BP 충족' : '추정 부족 ' + bp(combo.remaining_bp))));
        for (const item of combo.items) {
          const line = el('div', 'combo-item');
          if (item.image_url) { const image = el('img'); image.src = item.image_url; image.alt = ''; image.loading = 'lazy'; line.append(image); }
          const info = el('div'); info.append(link(item.name, item.url), el('small', '', `${item.quantity}개 · ${new Intl.NumberFormat('ko-KR').format(item.bp_per_fc)} BP/FC · ` + (item.estimate_kind === 'fixed' ? '확정 보상' : item.estimate_kind === 'reference' ? '검색 배수로 추정' : '기본 배수 가정')));
          if (item.estimate_source_url) info.append(link('배수 출처 ↗', item.estimate_source_url));
          line.append(info); panel.append(line);
        }
        if (combo.search_capped) panel.append(el('p', 'funding-disclosure', `계산 범위 ${new Intl.NumberFormat('ko-KR').format(combo.search_fc_limit)} FC 이내의 결과입니다.`));
        panel.append(el('p', 'funding-disclosure', '확률형 보상을 BP로 환산한 추정치입니다. 실제 획득량이나 스쿼드 구매를 보장하지 않습니다.'));
        results.append(panel);
      }
      if (data.products.length) results.append(el('h3', 'product-alternatives', '상품별 대안 비교'));
      if (!data.products.length) results.append(el('p', 'funding-empty', data.shortage_bp === 0 ? '보유 BP로 구매 대상 선수의 기준가를 충족합니다. 추가 상품 구매가 필요하지 않습니다.' : '설정한 FC 한도와 스쿼드에 맞는 판매 상품이 없습니다. 구매 한도를 조정하거나 공식 웹상점에서 확인하세요.'));
      for (const product of data.products) {
        const card = el('article', 'funding-product');
        if (product.image_url) { const image = el('img'); image.src = product.image_url; image.alt = ''; image.loading = 'lazy'; image.addEventListener('error', () => { image.hidden = true; }); card.append(image); }
        else card.append(el('div'));
        const body = el('div');
        body.append(el('span', 'product-kind', product.guaranteed_bp ? '확정 BP' : product.estimate_kind === 'reference' ? '검색 배수 · 추정' : '기본 배수 · 추정'), el('h3', '', product.name), el('p', '', product.reason));
        if (product.matched_players.length) body.append(el('p', '', '관련 선수 · ' + product.matched_players.join(', ')));
        body.append(el('p', 'product-rewards', product.rewards));
        body.append(el('p', '', product.period + (product.limit_text ? ' · ' + product.limit_text : '')));
        const amount = el('div', 'product-amount');
        amount.append(el('strong', '', new Intl.NumberFormat('ko-KR').format(product.total_fc) + ' FC'), el('small', '', `${product.quantity}개 · 개당 ${new Intl.NumberFormat('ko-KR').format(product.price_fc)} FC`));
        amount.append(el('p', 'product-expected', (product.total_guaranteed_bp === null ? '예상 ' : '확정 ') + bp(product.total_expected_bp)));
        body.append(el('p', '', `개당 ${new Intl.NumberFormat('ko-KR').format(product.price_fc)} FC × ${new Intl.NumberFormat('ko-KR').format(product.bp_per_fc)} BP/FC · ` + (product.estimate_kind === 'reference' ? '검색 배수 적용' : product.estimate_kind === 'fixed' ? '확정 BP 보상' : '기본 배수 가정')));
        if (product.estimate_source_url) body.append(link('배수 출처 ↗', product.estimate_source_url));
        if (product.remaining_bp !== null) amount.append(el('small', '', '추정 부족 ' + bp(product.remaining_bp)));
        amount.append(link('공식 상품 확인 ↗', product.url)); card.append(body, amount); results.append(card);
      }
      source.append(document.createTextNode(`조회 ${data.checked_at} KST · `), link('넥슨 공식 웹상점', data.source_url), document.createTextNode(' · '), link('아이템 전체 확률', data.probability_url), document.createTextNode(' · '), link('검색 배수 · FC INFO', data.efficiency_source_url));
    } catch (error) {
      results.replaceChildren(el('p', 'funding-empty', error.message || '상품 정보를 불러오지 못했습니다.'));
      const retry = el('button', 'funding-retry', '다시 시도'); retry.type = 'button'; retry.addEventListener('click', recommend); results.append(retry);
    } finally { busy = false; button.disabled = false; results.removeAttribute('aria-busy'); }
  }
  form.addEventListener('submit', event => { event.preventDefault(); recommend(); });
  document.querySelectorAll('input[name="held"]').forEach(input => input.addEventListener('change', recommend));
  recommend();
})();
