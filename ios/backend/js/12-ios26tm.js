(function(){
  "use strict";
  var root=document.documentElement;
  var KEY="ck_tm_s";
  var META=[
    {k:"自动整理",n:"整理",s:"重命名 · 分类移动 · 字幕",i:"Auto"},
    {k:"通知设置",n:"通知",s:"推送渠道与发送时间",i:"Bell"},
    {k:"媒体库刷新",n:"媒体库",s:"整理完成后通知刷新",i:"Media"},
    {k:"基础识别",n:"识别",s:"TMDB 密钥 · 语言 · CK",i:"Find"},
    {k:"命名样式",n:"命名",s:"文件夹与文件名模板",i:"Tag"},
    {k:"待整理目录",n:"目录",s:"来源目录与扫描范围",i:"Folder"},
    {k:"扫描筛选",n:"筛选",s:"类型 · 体积等过滤条件",i:"Filter"},
    {k:"自定义分类",n:"规则",s:"按关键词指定分类目录",i:"Rules"}
  ];
  function setTab(){
    var p=document.querySelector(".tab-pane.active");
    root.setAttribute("data-tab",p&&p.id?p.id.replace(/^tab/,"").toLowerCase():"scan");
  }
  var panes=document.querySelectorAll(".tab-pane");
  var mo=new MutationObserver(setTab);
  for(var i=0;i<panes.length;i++)mo.observe(panes[i],{attributes:true,attributeFilter:["class"]});
  setTab();

  var hero=document.querySelector(".hero");
  if(hero){
    var ht=document.createElement("button");
    ht.type="button";
    ht.className="tm-hero-t";
    ht.setAttribute("aria-label","展开或收起顶部");
    ht.addEventListener("click",function(){hero.classList.toggle("tm-open");});
    hero.appendChild(ht);
  }

  var pane=document.getElementById("tabTmdb");
  var card=document.querySelector("#tabTmdb > .card");
  if(!pane||!card)return;
  var ds=[].slice.call(card.querySelectorAll("details.tmdb-config")).filter(function(d){return !!d.querySelector("summary");});
  if(!ds.length)return;

  var nav=document.createElement("div");
  nav.className="tm-nav";
  var chips=[];
  var h2=card.querySelector("h2");
  if(h2&&h2.parentNode)h2.parentNode.insertBefore(nav,h2.nextSibling);
  else card.insertBefore(nav,card.firstChild);

  var cur=0;
  function show(i,doScroll){
    if(i<0||i>=ds.length)i=0;
    cur=i;
    ds.forEach(function(d,k){d.classList.toggle("tm-cur",k===i);});
    chips.forEach(function(c,k){c.classList.toggle("on",k===i);});
    pane.setAttribute("data-s",String(i));
    if(i===0)chips[0].classList.remove("has-dot");
    try{localStorage.setItem(KEY,String(i));}catch(e){}
    var on=chips[i];
    if(on&&nav.scrollTo)nav.scrollTo({left:Math.max(0,on.offsetLeft-12),behavior:"smooth"});
    if(doScroll){
      var y=card.getBoundingClientRect().top+window.pageYOffset-64;
      if(window.pageYOffset>y)window.scrollTo({top:Math.max(0,y),behavior:"smooth"});
    }
  }

  ds.forEach(function(d,idx){
    var sm=d.querySelector("summary");
    var raw=(sm.textContent||"").trim(),m=null;
    for(var j=0;j<META.length;j++){
      if(raw.indexOf(META[j].k)>=0){m=META[j];break;}
    }
    if(!m)m={n:raw.slice(0,3),s:"",i:"Auto"};
    sm.textContent="";
    var ic=document.createElement("span");
    ic.className="tm-ic tm-i"+m.i;
    var c=document.createElement("span");
    c.className="tm-c";
    var b=document.createElement("b");
    b.textContent=raw;
    var sg=document.createElement("small");
    sg.textContent=m.s;
    c.appendChild(b);
    c.appendChild(sg);
    sm.appendChild(ic);
    sm.appendChild(c);
    d.classList.add("tm-sec");
    d.open=true;
    var chip=document.createElement("button");
    chip.type="button";
    chip.className="tm-chip";
    chip.textContent=m.n;
    chip.addEventListener("click",function(){show(idx,true);});
    nav.appendChild(chip);
    chips.push(chip);
  });

  card.addEventListener("toggle",function(e){
    var d=e.target;
    if(ds.indexOf(d)>=0&&!d.open)d.open=true;
  },true);

  var start=0;
  try{
    var v=parseInt(localStorage.getItem(KEY),10);
    if(v>=0&&v<ds.length)start=v;
  }catch(e){}
  try{
    var q=new URLSearchParams(window.location.search);
    if(q.get("tab")==="tmdb"&&q.get("view")==="notifications")start=1;
  }catch(e){}
  show(start,false);

  var resCard=document.getElementById("tmdbResultCard");
  if(resCard){
    var vis=function(){return resCard.style.display!=="none";};
    var was=vis();
    new MutationObserver(function(){
      var now=vis();
      if(now&&!was&&cur!==0)chips[0].classList.add("has-dot");
      if(!now)chips[0].classList.remove("has-dot");
      was=now;
    }).observe(resCard,{attributes:true,attributeFilter:["style"]});
  }
})();
