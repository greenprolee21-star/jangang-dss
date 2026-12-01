"""정화 과정 3D 타임랩스: ⑦ 공정 시뮬레이션 결과를 위성영상 위 3D 장면으로 달마다 재생한다 (deck.gl).

블록(약 50 m)마다 회차 중앙값 날짜로 상태를 정한다.
  오염(아직 손대지 않음) → 공사 중(굴착 시작 ~ 되메움, 식물정화는 첫 식재 ~ 기준 도달) → 정화·되메움 완료 → 식재
바닥은 위성영상(장항은 거의 평지)이고, 블록 상태는 지면에 얇게 덮어 그린다(상자로 세우지 않음).
식재 뒤 풀은 식생 정착(VEG_ESTABLISH_MONTHS)까지 점점 짙어지고, 나무는 해마다 조금씩 커지는 모습으로 그린다.
고사리(식물정화) 블록은 해마다 봄에 돋아 여름까지 자라고 가을 수확일에 베어진다.
나무·풀·고사리의 모양과 크기는 그림을 위한 표현이며 계산값이 아니다(수고·피복률을 계산하지 않음). 상태 날짜만 시뮬레이션 값이다.
deck.gl은 unpkg CDN에서 불러오므로 인터넷 연결이 필요하다.
"""
import json

import numpy as np

DECK_URL = "https://unpkg.com/deck.gl@8.9.35/dist.min.js"
GROW_YEARS = 5          # 나무가 그림에서 다 자란 크기에 닿는 햇수 (표현용)


def _median_day(a: np.ndarray) -> np.ndarray:
    """회차별 날짜(NaN = 기간 안에 안 일어남) → 블록별 중앙값. 절반 넘게 안 일어나면 -1(없음)."""
    x = np.where(np.isnan(a), np.inf, a)
    m = np.median(x, axis=0)
    return np.where(np.isfinite(m), np.round(m), -1).astype(int)


def build_data(res: dict, veg_months: float, harvest_mmdd: int, plant_mmdd: int, block_m: float = 50.0) -> dict:
    u = res["units"]
    dates = res["dates"]
    exc = _median_day(res["exc_start"])
    pst = _median_day(res["phyto_start"])
    start = np.where(exc >= 0, exc, pst)
    blocks = [{"lat": round(float(u.lat[k]), 6), "lon": round(float(u.lon[k]), 6), "m": str(u.method[k]),
               "s": int(start[k]), "c": int(c), "b": int(b), "p": int(p)}
              for k, (c, b, p) in enumerate(zip(_median_day(res["clean"]), _median_day(res["backfill"]),
                                                _median_day(res["plant"])))]
    last = max([b["p"] for b in blocks] + [b["c"] for b in blocks] + [0])
    n_months = int(np.ceil(last / 30.44 + max(veg_months, 36))) + 1
    n_months = min(n_months, int(len(dates) / 30.44))
    lab = lambda m: dates[min(int(m * 30.44), len(dates) - 1)]
    labels = [f"{lab(m).year}.{lab(m).month:02d}" for m in range(n_months + 1)]
    return {"blocks": blocks, "months": n_months, "labels": labels, "veg": float(veg_months), "grow": GROW_YEARS,
            "harvest": int(harvest_mmdd), "sprout": int(plant_mmdd), "start_month": int(dates[0].month),
            "half": block_m / 2, "lat0": float(np.mean(u.lat)), "lon0": float(np.mean(u.lon))}


def html(data: dict, tile_url: str, credit: str, height: int = 560) -> str:
    return (_TEMPLATE.replace("__DECK__", DECK_URL).replace("__DATA__", json.dumps(data, ensure_ascii=False))
            .replace("__TILE__", tile_url).replace("__CREDIT__", credit)
            .replace("__H__", str(height)))


_TEMPLATE = r"""<!doctype html><html><head><meta charset="utf-8">
<script src="__DECK__"></script>
<link href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css" rel="stylesheet">
<style>
 body{margin:0;font-family:Pretendard,sans-serif;background:#0b0e14}
 #wrap{position:relative;height:__H__px;border-radius:20px;overflow:hidden;background:linear-gradient(#0f1420,#141822)}
 #bar{position:absolute;left:14px;right:14px;bottom:14px;z-index:3;background:rgba(20,24,34,.96);border-radius:16px;
      padding:10px 14px;display:flex;align-items:center;gap:12px;box-shadow:0 6px 20px rgba(0,0,0,.12)}
 #play{border:none;background:#34e5a0;color:#fff;border-radius:12px;width:44px;height:36px;font-size:16px;cursor:pointer}
 #t{flex:1;accent-color:#34e5a0}
 #lab{min-width:150px;font-weight:800;color:#f1f5f9;font-size:15px}
 #lab small{display:block;font-weight:600;color:#64708a;font-size:11px}
 select{border:1px solid rgba(255,255,255,.1);border-radius:10px;padding:4px 6px;font-family:inherit;color:#9aa5b8;background:#141822}
 #stat{position:absolute;left:14px;top:14px;z-index:3;display:flex;gap:8px;flex-wrap:wrap}
 .s{background:rgba(20,24,34,.95);border-radius:12px;padding:6px 10px;font-size:12px;color:#9aa5b8;font-weight:600;
    box-shadow:0 3px 10px rgba(0,0,0,.08)}
 .s b{font-size:15px;color:#f1f5f9;margin-left:4px} .dot{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px}
 #cr{position:absolute;right:10px;bottom:74px;z-index:3;font-size:9px;color:#fff;background:rgba(0,0,0,.45);padding:2px 6px;border-radius:4px;max-width:70%}
 #cr a{color:#fff}
</style></head><body>
<div id="wrap"><div id="stat"></div><div id="cr">__CREDIT__</div>
<div id="bar"><button id="play">▶</button><div id="lab"></div><input id="t" type="range" min="0" step="0.25" value="0">
<select id="cam"><option value="near" selected>가까이</option><option value="far">전체</option></select>
<select id="spd"><option value="0.15">느리게</option><option value="0.35" selected>보통</option><option value="0.8">빠르게</option></select></div></div>
<script>
const D = __DATA__;
const DAY = 30.44;
const TE = [];   // 장항은 거의 평지라 지형 대신 평평한 위성영상 (지형 타일 가장자리 누락·덮개 줄무늬 방지)
const LAT_M = 110574, LON_M = 111320*Math.cos(D.lat0*Math.PI/180);
function sq(b){const dx=D.half/LON_M, dy=D.half/LAT_M; return [[b.lon-dx,b.lat-dy],[b.lon+dx,b.lat-dy],[b.lon+dx,b.lat+dy],[b.lon-dx,b.lat+dy]];}
D.blocks.forEach(b=>{b.poly=sq(b);});
function rnd(seed){let x=Math.sin(seed*12.9898)*43758.5453;return x-Math.floor(x);}
const LEAF=[[46,84,44],[58,98,50],[72,110,56],[88,118,62],[54,90,60]];
const trees=[], ferns=[];
D.blocks.forEach((b,i)=>{
  if(b.m!=='C'){ for(let k=0;k<14;k++){const r1=rnd(i*31+k*7.1), r2=rnd(i*17+k*3.3), r3=rnd(i*5+k*1.7), r4=rnd(i*3+k*9.1);
    trees.push({b, pos:[b.lon+(r1-.5)*1.85*D.half/LON_M, b.lat+(r2-.5)*1.85*D.half/LAT_M], v:.75+.5*r3, conifer:r4>.6,
                rot:r1*360, leaf:LEAF[Math.floor(r4*LEAF.length)], lag:r3*.6});}}
  else { for(let k=0;k<40;k++){const r1=rnd(i*11+k*2.7), r2=rnd(i*19+k*5.9);
    ferns.push({b, pos:[b.lon+(r1-.5)*1.9*D.half/LON_M, b.lat+(r2-.5)*1.9*D.half/LAT_M], v:.7+.6*rnd(i+k*1.3), rot:r2*360});}}
});
// 메시 (단위: m)
function mesh(parts){const P=[],N=[],I=[];parts.forEach(pt=>pt(P,N,I,P.length/3));
  return {attributes:{POSITION:{value:new Float32Array(P),size:3},NORMAL:{value:new Float32Array(N),size:3}},indices:{value:new Uint32Array(I),size:1}};}
function cone(r,h0,h1,seg,ox=0,oy=0){return (P,N,I,b)=>{P.push(ox,oy,h1);N.push(0,0,1);for(let s=0;s<=seg;s++){const a=s/seg*2*Math.PI;
  P.push(ox+r*Math.cos(a),oy+r*Math.sin(a),h0);N.push(Math.cos(a),Math.sin(a),r/(h1-h0));}for(let s=1;s<=seg;s++)I.push(b,b+s,b+s+1);};}
function cyl(r,h,seg){return (P,N,I,b)=>{for(let s=0;s<=seg;s++){const a=s/seg*2*Math.PI,c=Math.cos(a),si=Math.sin(a);
  P.push(r*c,r*si,0,r*.7*c,r*.7*si,h);N.push(c,si,0,c,si,0);}for(let s=0;s<seg;s++){const k=b+s*2;I.push(k,k+1,k+2,k+1,k+3,k+2);}};}
function blob(r,h,seg,z0,ox=0,oy=0){return (P,N,I,b)=>{const rings=7;for(let j=0;j<=rings;j++){const t=j/rings*Math.PI,z=z0+h*(1-Math.cos(t))/2,rr=r*Math.sin(t)*(1+.12*Math.sin(j*2.3));
  for(let s=0;s<=seg;s++){const a=s/seg*2*Math.PI,w=1+.1*Math.sin(a*3+j);P.push(ox+rr*w*Math.cos(a),oy+rr*w*Math.sin(a),z);N.push(Math.sin(t)*Math.cos(a),Math.sin(t)*Math.sin(a),-Math.cos(t));}}
  for(let j=0;j<rings;j++)for(let s=0;s<seg;s++){const a=b+j*(seg+1)+s,c=a+seg+1;I.push(a,c,a+1,a+1,c,c+1);}};}
function fronds(n,len){return (P,N,I,b)=>{for(let k=0;k<n;k++){const a=k/n*2*Math.PI+(k%2)*.3,ca=Math.cos(a),sa=Math.sin(a),o=b+k*4,l=len*(.75+.25*(k%3)/2);
  P.push(-sa*.06,ca*.06,0, sa*.06,-ca*.06,0, ca*l*.55-sa*.12,sa*l*.55+ca*.12,l*.55, ca*l,sa*l,l*.35);
  N.push(0,0,1,0,0,1,0,0,1,0,0,1);I.push(o,o+1,o+2,o+1,o+3,o+2);}};}
// 다 자란 크기: 활엽 약 7 m, 침엽 약 8 m, 고사리 약 0.8 m (그림 표현)
const BROAD = mesh([cyl(.18,2.4,7), blob(2.2,3.6,12,2.0), blob(1.5,2.6,10,3.4,.9,.4), blob(1.4,2.4,10,3.0,-.8,-.6)]);
const CONIFER = mesh([cyl(.16,1.2,7), cone(1.7,1.0,4.6,12), cone(1.3,3.0,6.4,12), cone(.85,4.8,8.0,12)]);
const FERN = mesh([fronds(11,.8)]);
const smooth = x => x<=0?0:x>=1?1:x*x*(3-2*x);
function stateOf(b,day){
  if(b.s<0||day<b.s) return 'dirty';
  if(b.m==='C') return (b.c>=0&&day>=b.c)?'green':'phyto';
  if(b.b<0||day<b.b) return 'work';
  if(b.p<0||day<b.p) return 'clean';
  return 'green';
}
function mmdd(day){const m=(D.start_month-1+day/DAY)%12, mi=Math.floor(m); return (mi+1)*100+Math.floor((m-mi)*30)+1;}
const sat = new deck.TileLayer({id:'sat', data:'__TILE__', minZoom:0, maxZoom:19, tileSize:256, refinementStrategy:'best-available',
  renderSubLayers:p=>{const {west,south,east,north}=p.tile.bbox;return new deck.BitmapLayer(p,{data:null,image:p.data,bounds:[west,south,east,north]});}});
const lights = new deck.LightingEffect({amb:new deck.AmbientLight({color:[255,255,255],intensity:1.0}),
  sun:new deck._SunLight({timestamp:Date.UTC(2026,4,20,4),color:[255,248,235],intensity:1.3})});
const CAM={near:{latitude:D.lat0-0.0010,longitude:D.lon0-0.0012,zoom:17.4,pitch:62,bearing:-28},
           far:{latitude:D.lat0-0.005,longitude:D.lon0,zoom:15.0,pitch:50,bearing:-20}};
let month=0, playing=false;
const el=document.getElementById('t'); el.max=D.months;
const dk = new deck.DeckGL({container:'wrap', initialViewState:CAM.near, controller:true, layers:[], effects:[lights],
  useDevicePixels:Math.max(window.devicePixelRatio||1,2), parameters:{blend:true},
  getTooltip:({object})=>object&&object.m&&`블록 · ${({D:'토양세척',F:'반출처리',B:'안정화',C:'고사리 식물정화'})[object.m]}`});
document.getElementById('cam').onchange=e=>dk.setProps({initialViewState:{...CAM[e.target.value],transitionDuration:1200}});
const COL = {dirty:[200,70,60,40], work:[118,88,62,200], clean:[168,150,118,170], phyto:[140,132,96,120]};
function render(){
  const day=month*DAY, md=mmdd(day);
  const cnt={dirty:0,work:0,clean:0,green:0};
  D.blocks.forEach(b=>{b.st=stateOf(b,day);cnt[b.st==='phyto'?'work':b.st]++;});
  const grass = b => smooth((day-b.p)/(D.veg*DAY));
  const tg = t => smooth((day-t.b.p)/(D.grow*365*1) - t.lag*.15);
  const season = (md>=D.sprout && md<D.harvest) ? smooth(((Math.floor(md/100)-Math.floor(D.sprout/100))*30+(md%100)-(D.sprout%100))/75) : 0;
  const layers=[sat,
    new deck.PolygonLayer({id:'state',data:D.blocks,getPolygon:b=>b.poly,extruded:false,stroked:false,pickable:true,extensions:TE,
      getFillColor:b=>{if(b.st==='green'){const g=grass(b);return [128-40*g,150-6*g,84-30*g,70+50*g];} return COL[b.st];},
      updateTriggers:{getFillColor:month}}),
    new deck.SimpleMeshLayer({id:'broad',data:trees.filter(t=>!t.conifer&&t.b.p>=0&&day>=t.b.p),mesh:BROAD,extensions:TE,
      getPosition:t=>[...t.pos,.3], getOrientation:t=>[0,t.rot,0], getScale:t=>{const s=t.v*(.28+.72*tg(t));return [s,s,s];},
      getColor:t=>t.leaf, updateTriggers:{getScale:month}, material:{ambient:.55,diffuse:.6,shininess:2,specularColor:[20,20,20]}}),
    new deck.SimpleMeshLayer({id:'conifer',data:trees.filter(t=>t.conifer&&t.b.p>=0&&day>=t.b.p),mesh:CONIFER,extensions:TE,
      getPosition:t=>[...t.pos,.3], getOrientation:t=>[0,t.rot,0], getScale:t=>{const s=t.v*(.28+.72*tg(t));return [s,s,s];},
      getColor:t=>[t.leaf[0]-12,t.leaf[1]-10,t.leaf[2]-4], updateTriggers:{getScale:month}, material:{ambient:.55,diffuse:.6,shininess:2,specularColor:[20,20,20]}}),
    new deck.SimpleMeshLayer({id:'fern',data:ferns.filter(f=>f.b.s>=0&&day>=f.b.s&&!(f.b.c>=0&&day>=f.b.c)),mesh:FERN,extensions:TE,
      getPosition:f=>[...f.pos,.3], getOrientation:f=>[0,f.rot,0], getScale:f=>{const s=f.v*Math.max(season,.02);return [s,s,s];},
      getColor:[92,140,62], updateTriggers:{getScale:month}, material:{ambient:.55,diffuse:.55}})];
  dk.setProps({layers});
  document.getElementById('lab').innerHTML=`착공 후 ${Math.floor(month)}개월<small>${D.labels[Math.min(Math.floor(month),D.labels.length-1)]} · 블록 중앙값 일정</small>`;
  const n=D.blocks.length, pc=k=>Math.round(cnt[k]/n*100);
  document.getElementById('stat').innerHTML=[['오염','dirty',[200,70,60]],['공사 중','work',[124,92,64]],['정화·되메움','clean',[178,156,120]],['식재·식생','green',[90,150,60]]]
    .map(([t,k,c])=>`<span class="s"><span class="dot" style="background:rgb(${c})"></span>${t}<b>${pc(k)}%</b></span>`).join('');
  el.value=month;
}
el.oninput=()=>{month=+el.value;render();};
const btn=document.getElementById('play');
btn.onclick=()=>{playing=!playing;btn.textContent=playing?'❚❚':'▶';if(playing&&month>=D.months)month=0;};
let last=performance.now();
function loop(t){const dt=(t-last)/1000;last=t;if(playing){month=Math.min(D.months,month+dt*(+document.getElementById('spd').value)*6);
  if(month>=D.months){playing=false;btn.textContent='▶';} render();} requestAnimationFrame(loop);}
render(); requestAnimationFrame(loop);
</script></body></html>"""
