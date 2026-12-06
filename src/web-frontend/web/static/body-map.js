// Paired paths are drawn on the left, then mirrored around the centre line.
const deltoid='M43 48 Q31 48 29 62 Q30 70 39 69 L48 54Z';
const arm='M30 72 Q38 67 39 75 L33 99 Q28 106 24 99Z';
const outside=[
  ['head','M57 16 Q58 3 70 3 Q83 3 83 17 L81 28 Q77 37 70 38 Q62 37 59 28Z'],
  ['neck','M63 39 L77 39 L79 47 L61 47Z'],
];
const paired=[
  ['shoulders',deltoid],['forearms','M23 104 Q29 101 31 107 L24 138 L19 141 L19 128Z'],
  ['hands','M18 143 L24 142 L23 154 Q18 162 16 153Z'],
  ['feet','M51 261 L60 261 L60 271 L45 273 Q43 269 51 261Z'],
];
const front=[
  ['chest','M47 52 Q56 48 68 50 L68 74 Q57 80 43 72Z'],
  ['biceps',arm],['obliques','M44 78 L53 82 L56 115 L49 110Z'],
  ['quads','M48 126 Q55 119 67 130 L64 173 L58 195 Q51 192 50 181Z'],
  ['shins','M51 201 Q57 195 62 201 L59 257 L53 257Z'],
];
const back=[
  ['triceps',arm],['lats','M44 64 L54 69 L66 82 L65 99 L52 114 L46 99Z'],
  ['glutes','M49 125 Q56 117 68 123 L68 144 Q61 154 49 147Z'],
  ['hamstrings','M49 153 Q57 157 66 151 L63 181 L58 196 L51 191Z'],
  ['gastrocnemius','M51 201 Q57 194 62 201 L63 218 Q60 232 54 230 L50 220Z'],
  ['soleus','M50 224 Q56 239 62 225 L58 254 L54 258Z'],
];
function path(parent, region, d, mirror, active, select, preview) {
  const node=document.createElementNS('http://www.w3.org/2000/svg','path');
  node.setAttribute('d',d);
  if(mirror)node.setAttribute('transform','translate(140 0) scale(-1 1)');
  node.dataset.region=region;
  node.classList.toggle('logged',active.has(region));
  if(active.has(region)||region==='digestive'){
    node.setAttribute('role','button'); node.setAttribute('tabindex','0');
    node.setAttribute('aria-label',region==='digestive'?'Stomach · meals':region);
    node.onclick=()=>select(region);
    node.onkeydown=event=>{if(['Enter',' '].includes(event.key)){event.preventDefault();select(region);}};
  }
  if(active.has(region)){
    node.setAttribute('aria-describedby','region-preview');
    node.onpointerenter=()=>preview(node,region);
    node.onfocus=()=>preview(node,region);
    node.onpointerleave=node.onblur=()=>preview(null);
    node.addEventListener('keydown',event=>{if(event.key==='Escape')preview(null);});
  }
  parent.append(node);
}
export function drawBody(frontNode,backNode,rows,select,preview){
  const active=new Set(rows.flatMap(row=>row.regions));
  for(const [node,muscles] of [[frontNode,front],[backNode,back]]){
    node.replaceChildren();
    const draw=(region,d,mirror=false)=>path(node,region,d,mirror,active,select,preview);
    outside.forEach(([r,d])=>draw(r,d));
    for(const [r,d] of [...paired,...muscles]){draw(r,d);draw(r,d,true);}
    if(node===frontNode){
      draw('core','M55 80 Q70 84 85 80 L82 116 L70 125 L58 116Z');
      draw('digestive','M76 85 Q80 87 80 94 Q84 90 89 92 Q98 96 93 105 Q89 115 78 113 Q73 111 70 115 L66 112 Q71 105 79 105 Q83 102 78 99 Q74 94 76 85Z');
    }else{
      draw('lower_back','M54 117 L68 102 L72 102 L86 117 Q78 115 70 121 Q62 115 54 117Z');
      draw('traps','M46 52 L62 46 L78 46 L94 52 L83 64 L70 77 L57 64Z');
    }
  }
}
