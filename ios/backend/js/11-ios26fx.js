(function(){
  "use strict";
  var KEY="ck_fx",pref={h:1,s:1},lastPtr=0;
  try{var o=JSON.parse(localStorage.getItem(KEY)||"null");if(o){pref.h=o.h?1:0;pref.s=o.s?1:0;}}catch(e){}
  function save(){try{localStorage.setItem(KEY,JSON.stringify(pref));}catch(e){}}
  function fx(h,s){
    var b=window.webkit&&window.webkit.messageHandlers&&window.webkit.messageHandlers.ck;
    if(!b)return;
    var m={};
    if(pref.h&&h)m.h=h;
    if(pref.s&&s)m.s=s;
    if(!m.h&&!m.s)return;
    try{b.postMessage(m);}catch(e){}
  }
  window.ckFx=fx;

  /* 按钮点击 */
  document.addEventListener("click",function(e){
    var t=e.target;
    if(!t||!t.closest)return;
    if(t.closest("summary,select,input,textarea,label.setting-switch-row,.fx-chip"))return;
    var b=t.closest("button");
    if(!b||b.disabled)return;
    var c=b.classList;
    if(c.contains("tab-btn"))return fx("select","tab");
    if(c.contains("lix-danger")||c.contains("backend-stop-btn"))return fx("rigid","tap");
    if(c.contains("btn-primary")||c.contains("backend-start-btn"))return fx("medium","tap");
    fx("light","tap");
  },true);

  /* 触控涟漪 + 记录最近一次触摸时间 */
  document.addEventListener("pointerdown",function(e){
    lastPtr=Date.now();
    var t=e.target;
    var b=t&&t.closest&&t.closest(".btn-primary,.btn-ghost,.backend-start-btn,.tab-btn");
    if(!b||b.disabled)return;
    var r=b.getBoundingClientRect(),i=document.createElement("i");
    i.className="fx-rip";
    i.style.left=(e.clientX-r.left)+"px";
    i.style.top=(e.clientY-r.top)+"px";
    b.appendChild(i);
    setTimeout(function(){if(i.parentNode)i.parentNode.removeChild(i);},650);
  },true);

  /* 折叠面板(toggle 不冒泡,用捕获) */
  document.addEventListener("toggle",function(e){
    var d=e.target;
    if(d&&d.tagName==="DETAILS"){if(d.dataset.q){delete d.dataset.q;return;}if(Date.now()-lastPtr<1500)fx("light",d.open?"open":"close");}
  },true);

  /* 开关与下拉框 */
  document.addEventListener("change",function(e){
    var t=e.target;
    if(!t||t.id==="fxH"||t.id==="fxS")return;
    if(t.tagName==="SELECT")return fx("select","tap");
    if(t.tagName==="INPUT"&&t.type==="checkbox"&&Date.now()-lastPtr<1500)fx("select",t.checked?"on":"off");
  },true);

  /* 弹窗显示/隐藏 */
  function vis(el){return getComputedStyle(el).display!=="none";}
  ["lixClearMask","dupDirMask","shDirMask","tmdbDirMask","tmdbFixMask","dupFailMask","lockOverlay"].forEach(function(id){
    var el=document.getElementById(id);
    if(!el)return;
    var st=vis(el);
    new MutationObserver(function(){
      var v=vis(el);
      if(v===st)return;
      st=v;
      if(id==="lockOverlay"){if(!v)fx("success","success");return;}
      fx("light",v?"open":"close");
    }).observe(el,{attributes:true,attributeFilter:["style","class"]});
  });

  /* 提示条:按颜色/文字区分成功、警告、错误 */
  var tt=document.getElementById("toast");
  if(tt){
    var shown=false,lastToast=0;
    new MutationObserver(function(){
      var on=parseFloat(tt.style.opacity)>=0.5||/(^|\s)show(\s|$)/.test(tt.className);
      if(!on){shown=false;return;}
      if(shown)return;
      shown=true;
      var now=Date.now();
      if(now-lastToast<250)return;
      lastToast=now;
      var cs=getComputedStyle(tt).backgroundColor.match(/\d+/g)||[0,0,0];
      var r=+cs[0],g=+cs[1],b=+cs[2],kind="success";
      if(/失败|错误|异常|出错|无法|超时/.test(tt.textContent||"")||(r>170&&g<110))kind="error";
      else if(r>170&&g>=110&&b<100)kind="warn";
      fx(kind==="success"?"success":kind==="warn"?"warning":"error",kind);
    }).observe(tt,{attributes:true,attributeFilter:["style","class"]});
  }

  /* 页签滑动指示器 */
  var tabs=document.querySelector(".tabs");
  if(tabs){
    var ind=document.createElement("span"),swT=0;
    ind.className="tab-ind";
    tabs.insertBefore(ind,tabs.firstChild);
    var place=function(anim){
      var a=tabs.querySelector(".tab-btn.active");
      if(!a||!a.offsetWidth)return;
      ind.style.transition=anim?"":"none";
      ind.style.width=a.offsetWidth+"px";
      ind.style.translate=a.offsetLeft+"px 0px";
      if(!tabs.classList.contains("has-ind"))tabs.classList.add("has-ind");
      if(anim){
        ind.classList.add("sw");
        clearTimeout(swT);
        swT=setTimeout(function(){ind.classList.remove("sw");},330);
      }
    };
    new MutationObserver(function(ms){
      for(var i=0;i<ms.length;i++){
        var tg=ms[i].target;
        if(tg&&tg.classList&&tg.classList.contains("tab-btn")){place(true);return;}
      }
    }).observe(tabs,{subtree:true,attributes:true,attributeFilter:["class"]});
    if(window.ResizeObserver)new ResizeObserver(function(){place(false);}).observe(tabs);
    window.addEventListener("resize",function(){place(false);});
    window.addEventListener("load",function(){place(false);});
    place(false);
  }

  /* 偏好开关(注入首页卡片底部) */
  var hero=document.querySelector(".hero");
  if(hero){
    var box=document.createElement("div");
    box.className="fx-prefs";
    box.innerHTML='<label class="fx-chip"><span>触感反馈</span><input type="checkbox" id="fxH"><span class="fx-sw"></span></label><label class="fx-chip"><span>操作音效</span><input type="checkbox" id="fxS"><span class="fx-sw"></span></label>';
    hero.appendChild(box);
    var ch=document.getElementById("fxH"),cs2=document.getElementById("fxS");
    ch.checked=!!pref.h;
    cs2.checked=!!pref.s;
    ch.addEventListener("change",function(){pref.h=ch.checked?1:0;save();if(pref.h)fx("medium",null);});
    cs2.addEventListener("change",function(){pref.s=cs2.checked?1:0;save();if(pref.s)fx(null,"success");});
  }
})();
