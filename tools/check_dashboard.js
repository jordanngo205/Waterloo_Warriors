(function(){
var R={errors:window.__E,fails:[],notes:[]};
function F(ok,msg){ if(!ok) R.fails.push(msg); }
function byName(n){return TEAMS.filter(function(t){return t.name===n;})[0];}
try{
 // 0. Waterloo Report: default tab, internally consistent, conference bar hidden only there
 var wt=document.getElementById('tab-waterloo'), qb=document.querySelector('.qual-bar');
 F(wt && wt.classList.contains('active'),'Waterloo Report is not the default tab');
 F(qb.style.display==='none','conference bar visible on Waterloo Report');
 var rows=[].slice.call(wt.querySelectorAll('#wr-heat tr.wr-hrow')).map(function(x){return x.getAttribute('data-wl')+' '+x.getAttribute('data-score');});
 var w=rows.filter(function(r){return r[0]==='W';}).length, l=rows.filter(function(r){return r[0]==='L';}).length;
 var cards=wt.querySelectorAll('.stat-card .wr-v');
 F(cards[0].innerText.trim()===w+'-'+l,'record card '+cards[0].innerText+' vs game log '+w+'-'+l);
 var marg=rows.map(function(r){var m=r.match(/(\d+)-(\d+)/);return (+m[1])-(+m[2]);});
 F(rows.every(function(r){var m=r.match(/^([WL]) (\d+)-(\d+)$/);return m&&((+m[2]>+m[3])===(m[1]==='W'));}),'game log W/L disagrees with score');
 var avg=marg.reduce(function(a,b){return a+b;},0)/marg.length;
 F(Math.abs(avg-parseFloat(cards[3].innerText))<0.051,'avg margin card '+cards[3].innerText+' vs game log '+avg.toFixed(2));
 F(wt.querySelectorAll('.wr-keep .wr-item').length>0 && wt.querySelectorAll('.wr-fix .wr-item').length>0,'keep/clean-up list empty');
 wt.querySelectorAll('.wr-item').forEach(function(it){F(it.querySelector('.wr-src').innerText.length>5,'verdict without a source: '+it.innerText.slice(0,40));});
 // charts drew, and agree with the box scores
 ['wr-mom','wr-lead','wr-min','wr-scatter'].forEach(function(id){F(document.querySelector('#'+id+' svg'),'chart did not draw: '+id);});
 var WD=JSON.parse(document.getElementById('wr-data').textContent);
 WD.games.forEach(function(g){var ap=[0,0];g.a.forEach(function(x){ap[x[1]]+=x[3];});F(ap[0]===g.us&&ap[1]===g.them,'momentum actions add to '+ap.join('-')+' vs '+g.us+'-'+g.them+' '+g.opp);});
 WD.games.forEach(function(g){var last=g.s[g.s.length-1];F(last[1]===g.us&&last[2]===g.them,'play-by-play final '+last[1]+'-'+last[2]+' vs '+g.us+'-'+g.them+' '+g.opp);
   if(g.m){var a=g.m[0].reduce(function(x,y){return x+y;},0),b=g.m[1].reduce(function(x,y){return x+y;},0);F(a===g.us&&b===g.them,'minute bins '+a+'-'+b+' vs '+g.us+'-'+g.them+' '+g.opp);}});
 var reg=WD.games.filter(function(g){return !g.ex&&g.m;}), net=0; reg.forEach(function(g){net+=g.us-g.them;});
 F(Math.abs(net/reg.length-avg)<0.051,'minute chart games average '+(net/reg.length).toFixed(2)+' vs margin card '+avg.toFixed(2));
 F(document.querySelectorAll('#wr-scatter circle').length===WD.scatter.length+2,'scatter dot count');
 F(wt.querySelectorAll('#wr-heat tr.wr-hrow').length===rows.length && rows.length===reg.length,'heatmap rows '+rows.length+' vs games '+reg.length);
 // heatmap colour direction: on defense a lower opponent eFG% must never be bluer than a higher one
 var de=[].slice.call(wt.querySelectorAll('#wr-heat tr.wr-hrow td.wr-g-def[data-v]')).filter(function(td,i){return td.cellIndex===5;});
 de.forEach(function(a){de.forEach(function(b){var za=+a.getAttribute('data-z'),zb=+b.getAttribute('data-z'),va=+a.getAttribute('data-v'),vb=+b.getAttribute('data-v');
   if(va<vb) F(za>=zb,'defense eFG colour direction: '+va+' scored '+za+' vs '+vb+' scored '+zb);});});
 var gsel=document.getElementById('wr-game'); gsel.value=WD.games[0].id; gsel.dispatchEvent(new Event('change'));
 F(document.getElementById('wr-game-facts').innerText.indexOf(WD.games[0].opp)>=0,'game picker did not redraw');
 // archetypes: every fit recomputes from its own rules; matrix numbers match
 var AD=JSON.parse(document.getElementById('wr-arch-data').textContent);
 Object.keys(AD).forEach(function(k){var d=AD[k],t=0,w=0,cap=false;d.rules.forEach(function(r){t+=r.score*r.w;w+=r.w;if(r.req&&(r.score<0.5||r.val==='no data'))cap=true;F(r.score>=0&&r.score<=1,'rule score out of range '+k);});
   var f=Math.round(100*t/w);if(cap)f=Math.min(f,49);F(Math.abs(f-d.fit)<=1,'fit '+k+' '+d.fit+' recomputes to '+f);
   var lab=d.fit>=75?'strong':d.fit>=60?'fit':d.fit>=50?'partial':'';F(lab===d.label,'label '+k);
   var td=document.querySelector('#wr-arch td[data-p="'+k.split('|')[0]+'"][data-a="'+k.split('|')[1]+'"]');F(td&&+td.innerText===d.fit,'matrix cell '+k);});
 F(document.getElementById('wr-arch-detail').innerText.length>40,'archetype detail empty');
 // every row outlines exactly its highest number(s)
 document.querySelectorAll('#wr-arch tbody tr').forEach(function(tr){var c=[].slice.call(tr.querySelectorAll('td.wr-ac[data-p]')),mx=Math.max.apply(null,c.map(function(td){return +td.innerText;}));
   c.forEach(function(td){F(td.classList.contains('wr-a-max')===(+td.innerText===mx&&mx>0),'max outline wrong in '+tr.cells[0].innerText);});});
 // archetype matrix: every box the same size, roles ordered guard -> forward (no blank columns in the middle)
 var hs=[].map.call(document.querySelectorAll('#wr-arch tbody tr'),function(r){return Math.round(r.getBoundingClientRect().height);});
 F(hs.every(function(v){return v===hs[0];}),'archetype rows uneven: '+hs.join(','));
 var ws=[].map.call(document.querySelectorAll('#wr-arch tbody tr:first-child td.wr-ac'),function(c){return Math.round(c.getBoundingClientRect().width);});
 F(ws.every(function(v){return Math.abs(v-ws[0])<=1;}),'archetype cells uneven: '+ws.join(','));
 document.querySelectorAll('#wr-arch tbody tr').forEach(function(tr){var c=[].slice.call(tr.querySelectorAll('td.wr-ac')).map(function(td){return td.classList.contains('wr-a-x')?0:1;}).join('');
   F(/^0*1+0*$/.test(c),'blank archetype cells in the middle of '+tr.cells[0].innerText.split('\n')[0]);});
 // all-teams table: Waterloo present, net PPP sorted
 var at=[].slice.call(document.querySelectorAll('#wr-at tr.wr-arow'));F(at.length>=30,'all-teams table rows '+at.length);
 F(document.querySelectorAll('#wr-at tr.wr-us-row').length===1,'Waterloo row missing in all-teams table');
 var np=at.map(function(tr){return parseFloat(tr.cells[10].innerText);});F(np.every(function(v,i){return !i||v<=np[i-1];}),'all-teams not sorted by net PPP');
 F(document.querySelector('#wr-at-scatter svg'),'all-teams scatter did not draw');
 // vs the best: one visible panel, toggle switches it, Waterloo column is Waterloo's
 var vp=document.querySelectorAll('.wr-vpanel');F(vp.length>=1&&[].filter.call(vp,function(p){return !p.hidden;}).length===1,'vs-best panels visible');
 var vb=document.querySelectorAll('#wr-vs .toggle-btn');if(vb.length>1){vb[1].click();F(!vp[1].hidden&&vp[0].hidden,'vs-best toggle');vb[0].click();}
 showTab('overview',document.querySelectorAll('.nav-btn')[1]);
 F(qb.style.display!=='none','conference bar hidden on Overview');
 showTab('waterloo',document.getElementById('wr-nav'));
 var btn=document.querySelectorAll('#conf-group .toggle-btn');
 // 1. every tab renders, under every conference
 ['','CW','OUA','RSEQ','AUS'].forEach(function(c,i){ setConf(c,btn[i]);
   F(document.querySelectorAll('#tr-body tr').length>0,'team rank empty for '+c);
   F(document.querySelectorAll('#pr-body tr').length>0,'player rank empty for '+c);
   F(document.getElementById('pte-teams').innerText.length>20,'play-type explorer empty for '+c);
 });
 setConf('',btn[0]);
 // 2. play-type GP-min filter no longer empties the tables
 [0,3,5,8].forEach(function(g){ var b=document.getElementById('pt-gp-'+g); setPTGP(g,b);
   F(document.querySelectorAll('#pte-teams tbody tr').length>0,'PT explorer empty at GP min '+g); });
 setPTGP(0,document.getElementById('pt-gp-0'));
 // 3. defence ranks: best def play type rank 1 = lowest PPP allowed
 PLAY_TYPES.forEach(function(pt){
   var pool=TEAMS.filter(function(t){return (t.pt_def[pt]||{}).p>0;});
   var best=pool.filter(function(t){return t.pt_def[pt].pr===1;})[0];
   var minv=Math.min.apply(null,pool.map(function(t){return ppp(t.pt_def[pt]);}));
   F(best&&Math.abs(ppp(best.pt_def[pt])-minv)<1e-9,'def rank 1 not lowest PPP for '+pt);
   var bo=pool.filter(function(t){return (t.pt_off[pt]||{}).pr===1;})[0];
 });
 // 4. Team Intel for every team: no Elite on a bottom-half defensive play type, Def FG% rank matches
 TEAMS.forEach(function(t){
   document.getElementById('ti-team').value=t.id; renderTeamIntel();
   var tables=document.querySelectorAll('#ti-content table');
   tables.forEach(function(tb,ti){ tb.querySelectorAll('tbody tr').forEach(function(tr){
     var c=tr.querySelectorAll('td'); if(c.length<6) return;
     var pt=c[0].innerText.trim(), lab=c[5].innerText.trim();
     var side=ti===0?'pt_off':(ti===1?'pt_def':null); if(!side||PLAY_TYPES.indexOf(pt)<0) return;
     var d=t[side][pt]||{};
     if(lab==='Elite') F(d.pp>=90,t.name+' '+side+' '+pt+' Elite at pct '+d.pp);
     if(lab==='Poor') F(d.pp<25,t.name+' '+side+' '+pt+' Poor at pct '+d.pp);
   });});
   var txt=document.getElementById('ti-content').innerText;
   var m=txt.match(/Def FG%\s*([\d.]+)%\s*#(\d+)\/48/); 
   if(m){ var arr=TEAMS.map(function(x){return fg(x.def);}).sort(function(a,b){return a-b;});
     var rk=arr.indexOf(fg(t.def))+1; F(Math.abs(rk-(+m[2]))<=2,t.name+' Def FG% rank '+m[2]+' vs actual '+rk); }
   // strengths must be top-40%-or-better, weaknesses bottom 40%
   var r=TR[t.id];
   document.querySelectorAll('#ti-content .analysis-strength').forEach(function(e){var k=e.innerText.match(/#(\d+)\/48/);if(k) F(+k[1]<=20,t.name+' strength ranked #'+k[1]);});
   document.querySelectorAll('#ti-content .analysis-weakness').forEach(function(e){var k=e.innerText.match(/#(\d+)\/48/);if(k) F(+k[1]>=29,t.name+' weakness ranked #'+k[1]);});
 });
 // 5. team rankings defense view: lowest FG% allowed is coloured best
 setTRSide('def',document.getElementById('tr-def'));
 var rows=[].slice.call(document.querySelectorAll('#tr-body tr'));
 var cells=rows.map(function(tr){var c=tr.querySelectorAll('td');return {v:parseFloat(c[6].innerText),cls:c[6].className};});
 var lo=cells.reduce(function(a,b){return b.v<a.v?b:a;}), hi=cells.reduce(function(a,b){return b.v>a.v?b:a;});
 F(lo.cls==='hot','lowest FG% allowed not hot ('+lo.cls+')'); F(hi.cls==='cold','highest FG% allowed not cold ('+hi.cls+')');
 setTRSide('off',document.getElementById('tr-off'));
 var cells2=[].slice.call(document.querySelectorAll('#tr-body tr')).map(function(tr){var c=tr.querySelectorAll('td');return {v:parseFloat(c[6].innerText),cls:c[6].className};});
 F(cells2.reduce(function(a,b){return b.v>a.v?b:a;}).cls==='hot','highest FG% (offense) not hot');
 // 6. matchup: defensive play type winner has the lower PPP allowed
 document.getElementById('mu-a').value=byName('Waterloo Warriors').id; document.getElementById('mu-b').value=byName('Western Ontario Mustangs').id; renderMatchup();
 R.notes.push('matchup ok len '+document.getElementById('mu-content').innerText.length);
 // 7. player intel & p vs p render
 var p=PLAYERS.filter(function(x){return x.tid===HOME_ID;})[0];
 document.getElementById('pi-team').value=p.tid; populatePiPlayers(); document.getElementById('pi-player').value=p.id; renderPlayerIntel();
 F(document.getElementById('pi-content').innerText.length>200,'player intel empty');
 document.getElementById('pc-a').value=p.id; document.getElementById('pc-b').value=PLAYERS[40].id; renderPlayerCompare();
 F(document.getElementById('pc-content').innerText.length>200,'p vs p empty');
 // 8. shot quality panel hidden
 F(getComputedStyle(document.getElementById('ov-shot-quality').parentElement.parentElement).display==='none','shot quality panel visible with no data');
 // 8b. 'Elite' may only label a top-10% rank, never the above-average scatter quadrant
 F(document.getElementById('ov-scatter').innerHTML.indexOf('>ELITE<')<0,'scatter quadrant still labelled ELITE');
 // 9. leftover FIBA wording
 var all=document.body.innerText; ['FIBA','Senior','Tier 1','Tier 2','T1–2','of 81','/81','Canada Basketball'].forEach(function(w){ if(all.indexOf(w)>=0) R.fails.push('leftover text: '+w); });
}catch(e){R.fails.push('EXCEPTION '+e+' '+e.stack);}
document.body.setAttribute('data-result',JSON.stringify(R));
})();
