(function(){
  var root=document.documentElement,t=null;
  function isField(el){return el&&/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)&&!/^(checkbox|radio|button|submit)$/i.test(el.type||"");}
  document.addEventListener("focusin",function(e){if(isField(e.target)){clearTimeout(t);root.classList.add("kb");}});
  document.addEventListener("focusout",function(){clearTimeout(t);t=setTimeout(function(){root.classList.remove("kb");},120);});
})();
