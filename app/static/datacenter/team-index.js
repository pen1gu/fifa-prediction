(() => {
  const root=document.getElementById('team-index-chart');
  if(!root)return;
  const points=JSON.parse(document.getElementById('team-index-data').textContent);
  if(points.length<2)return;
  const svg=root.querySelector('svg');const ns='http://www.w3.org/2000/svg';
  const values=points.map(p=>p.index);
  const min=Math.min(...values,1000),max=Math.max(...values,1000);
  const padding=Math.max((max-min)*.2,1);
  const low=min-padding,high=max+padding;
  const time=day=>Date.parse(day+'T00:00:00+09:00');
  const end=time(root.dataset.end || points.at(-1).date);
  const start=root.dataset.start ? time(root.dataset.start) : end-6*86400000;
  const x=point=>22+(time(point.date)-start)/(end-start)*956;
  const y=value=>218-(value-low)/(high-low)*196;
  const create=(tag,attrs)=>{const node=document.createElementNS(ns,tag);Object.entries(attrs).forEach(([k,v])=>node.setAttribute(k,v));svg.append(node);return node;};
  for(let i=0;i<4;i++){
    const value=high-(high-low)*i/3;
    create('line',{x1:0,x2:1000,y1:y(value),y2:y(value),stroke:'#e7edf0','stroke-width':1,'vector-effect':'non-scaling-stroke'});
    const tick=document.createElement('span');tick.textContent=value.toLocaleString('ko-KR',{minimumFractionDigits:1,maximumFractionDigits:1});tick.style.top=(y(value)/240*100)+'%';root.querySelector('.team-index-yaxis').append(tick);
  }
  create('line',{x1:0,x2:1000,y1:y(1000),y2:y(1000),stroke:'#b6c5c9','stroke-width':1,'stroke-dasharray':'5 6','vector-effect':'non-scaling-stroke'});
  const defs=create('defs',{});const gradient=document.createElementNS(ns,'linearGradient');gradient.id='team-index-gradient';gradient.setAttribute('x1','0');gradient.setAttribute('y1','0');gradient.setAttribute('x2','0');gradient.setAttribute('y2','1');
  for(const [offset,opacity] of [[0,.2],[1,0]]){const stop=document.createElementNS(ns,'stop');stop.setAttribute('offset',offset);stop.setAttribute('stop-color','currentColor');stop.setAttribute('stop-opacity',opacity);gradient.append(stop);}defs.append(gradient);
  const coords=points.map(p=>`${x(p)},${y(p.index)}`).join(' ');
  create('polygon',{points:`${x(points[0])},240 ${coords} ${x(points.at(-1))},240`,fill:'url(#team-index-gradient)'});
  create('polyline',{points:coords,fill:'none',stroke:'currentColor','stroke-width':3,'stroke-linejoin':'round','stroke-linecap':'round','vector-effect':'non-scaling-stroke'});
  const guide=create('line',{x1:0,x2:0,y1:15,y2:230,stroke:'currentColor','stroke-opacity':.25,'stroke-dasharray':'4 4','vector-effect':'non-scaling-stroke'});
  const dot=create('circle',{r:4.5,fill:'white',stroke:'currentColor','stroke-width':2,'vector-effect':'non-scaling-stroke'});
  const output=root.querySelector('output');let selected=points.length-1;
  const bp=value=>new Intl.NumberFormat('ko-KR',{maximumFractionDigits:4}).format(value/1e8)+'억 BP';
  function show(index){
    selected=Math.max(0,Math.min(points.length-1,index));const p=points[selected];
    guide.setAttribute('x1',x(p));guide.setAttribute('x2',x(p));dot.setAttribute('cx',x(p));dot.setAttribute('cy',y(p.index));
    output.textContent=`${p.date.replaceAll('-','.')} · ${p.index.toLocaleString('ko-KR',{minimumFractionDigits:2,maximumFractionDigits:2})} pt · ${bp(p.value)}`;
  }
  root.addEventListener('pointermove',event=>{const rect=svg.getBoundingClientRect();const at=(event.clientX-rect.left)/rect.width*1000;let nearest=0;points.forEach((p,i)=>{if(Math.abs(x(p)-at)<Math.abs(x(points[nearest])-at))nearest=i;});show(nearest);});
  root.addEventListener('pointerleave',()=>show(points.length-1));
  root.addEventListener('keydown',event=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(event.key)){event.preventDefault();show(event.key==='Home'?0:event.key==='End'?points.length-1:selected+(event.key==='ArrowLeft'?-1:1));}});
  // Dates follow the observed window. Missing days have a label, never a made-up price.
  const axis=document.querySelector('.team-index-xaxis');
  for(let i=0;i<7;i++){const day=new Date(start+i*86400000);const label=document.createElement('span');label.textContent=new Intl.DateTimeFormat('ko-KR',{timeZone:'Asia/Seoul',month:'2-digit',day:'2-digit'}).format(day).replace(/\s/g,'').replace(/\.$/,'');axis.append(label);}
  show(selected);
})();
