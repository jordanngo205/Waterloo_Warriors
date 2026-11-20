(function(){
var R={errors:window.__E,fails:[]};
function F(ok,msg){ if(!ok) R.fails.push(msg); }
function near(a,b){ return a===null&&b===null || Math.abs(a-b)<0.051; }
try{
 // 1. every card's headline numbers equal the season summary recomputed from its own game log
 P.forEach(function(p){
   if(!p.covered) return;
   var s=p.seasons[0], gs=p.games.filter(function(g){return g.s!=='exh';});
   var re=summarize(gs);
   ['ppg','rpg','apg','ts','mpg'].forEach(function(k){ F(near(+(+re[k]).toFixed(1), s[k]), p.name+' '+k+' card '+s[k]+' vs log '+re[k]); });
   F(s.gp===gs.length, p.name+' GP '+s.gp+' vs '+gs.length);
   F(!gs.length || p.games[0].d>=gs[0].d, p.name+' games not newest-first');
 });
 // 2. every card renders; card shows the player's own numbers
 var cards=document.querySelectorAll('.card'); F(cards.length===P.length,'cards '+cards.length+' vs players '+P.length);
 cards.forEach(function(c){ var p=P.find(function(x){return x.slug===c.dataset.slug;}); if(!p.covered) return;
   var b=c.querySelectorAll('.stats b'); F(b[0].innerText===fmt(p.seasons[0].ppg), p.name+' card PPG text '+b[0].innerText); });
 // 3. status: "Played" only if she was in the team's last regular game
 var last=DATA.data_through;
 P.forEach(function(p){ if(p.st.rank===0) F(p.games.some(function(g){return g.d===last;}), p.name+' marked played but not in '+last); });
 // 4. filters partition sensibly, every filter renders
 FILTERS.forEach(function(f){ filter=f[0]; render(); var n=document.querySelectorAll('.card').length; F(n===P.filter(f[2]).length, 'filter '+f[0]+' shows '+n); });
 filter='all'; render();
 // 5. every player file opens, each season tab works, game log rows = games in that split
 P.forEach(function(p){ openPlayer(p); F(document.getElementById('dlg').open, p.name+' dialog not open');
   (p.seasons||[]).forEach(function(s){ openPlayer(p,s.key); var rows=document.querySelectorAll('#glog tr').length, n=gamesFor(p,s).length;
     F(rows===Math.min(n,10), p.name+' '+s.key+' log rows '+rows+' vs '+n); }); closePlayer(); });
 // 5b. shot charts: present for anyone with attempts, close to box-score FGA, every shot on the half court
 P.forEach(function(p){ if(!p.covered) return;
   (p.seasons||[]).forEach(function(s){
     var fga=gamesFor(p,s).reduce(function(a,g){return a+g.fga;},0), sh=(p.shots||{})[s.key]||[];
     if(fga>=5) F(sh.length>0, p.name+' '+s.key+' has '+fga+' FGA but no shot chart');
     F(sh.length<=fga+3, p.name+' '+s.key+' charted '+sh.length+' > FGA '+fga);
     sh.forEach(function(x){ F(x[0]>=-1&&x[0]<=51&&x[1]>=-6&&x[1]<=47, p.name+' shot off court '+x); });
   });
   var c=document.querySelector('.card[data-slug="'+p.slug+'"]'); var has=(p.shots.all||[]).length>0;
   F(!has || c.querySelector('.mini svg path.hex'), p.name+' card missing shot chart');
 });
 var pp=P.find(function(p){return (p.shots.all||[]).length>20;}); openPlayer(pp);
 F(document.querySelectorAll('#dlg path.hex').length>3, 'dialog shot chart missing'); closePlayer();
 // 6. ring view
 setView('ring'); F(document.querySelectorAll('#stage .ri').length===P.length,'ring items'); setView('grid');
 // 7. no leftover SWNT wording
 var txt=document.body.innerText+' '+document.title; ['Canada','NCAA','WNBA','Senior','National Team','Overseas'].forEach(function(w){ if(txt.indexOf(w)>=0) R.fails.push('leftover text: '+w); });
}catch(e){R.fails.push('EXCEPTION '+e+' '+e.stack);}
document.body.setAttribute('data-result',JSON.stringify(R));
})();
