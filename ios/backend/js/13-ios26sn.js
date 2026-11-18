(function(){
  "use strict";
  var b=window.webkit&&window.webkit.messageHandlers&&window.webkit.messageHandlers.sysnotify;
  if(!b)return;
  var busy=false;
  function pull(){
    if(busy||typeof window.fetchJson115!=="function")return;
    busy=true;
    window.fetchJson115("/api115/notify/system_pull",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"}).then(function(r){
      var items=(r&&r.items)||[];
      items.forEach(function(it){try{b.postMessage({id:it.id,title:it.title,body:it.body,stage:it.stage});}catch(e){}});
    }).catch(function(){}).then(function(){busy=false;});
  }
  setInterval(pull,2500);
  setTimeout(pull,1200);
})();
