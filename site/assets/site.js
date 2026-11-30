/* Casting Weekly: menu, site search, and the corrections form */
(function(){
"use strict";
var BASE = "/site/", CONTACT = "privacy@castingweekly.com", ENDPOINT = "https://oaltkxblacpjjecpauya.supabase.co/functions/v1/castingweekly-corrections";
var menu = document.getElementById("menu"), nav = document.getElementById("nav");
if(menu) menu.addEventListener("click", function(){ var o = nav.classList.toggle("open"); menu.setAttribute("aria-expanded", String(o)); });

var q = document.getElementById("q"), box = document.getElementById("hits"), data = null, hits = [], active = 0;
function load(){ if(data) return Promise.resolve(data);
  return fetch(BASE + "assets/search.json").then(function(r){ return r.json(); }).then(function(d){ data = d; return d; }); }
function render(){
  var t = q.value.toLowerCase().trim();
  if(!t || !data){ box.hidden = true; q.setAttribute("aria-expanded", "false"); return; }
  hits = data.filter(function(s){ return (s.n + " " + s.x + " " + s.k).toLowerCase().indexOf(t) >= 0; })
    .sort(function(a, b){ return a.w - b.w || a.n.localeCompare(b.n); }).slice(0, 8);
  box.innerHTML = "";
  hits.forEach(function(s, i){
    var a = document.createElement("a"); a.href = s.u; a.setAttribute("role", "option"); a.setAttribute("aria-selected", String(i === 0));
    a.textContent = s.n; var k = document.createElement("small"); k.textContent = s.k; a.appendChild(k); box.appendChild(a);
  });
  active = 0; box.hidden = !hits.length; q.setAttribute("aria-expanded", String(!!hits.length));
}
if(q){
  q.addEventListener("focus", load, {once:true});
  q.addEventListener("input", function(){ load().then(render); });
  q.addEventListener("keydown", function(e){
    if(e.key === "ArrowDown" || e.key === "ArrowUp"){ e.preventDefault(); if(!hits.length) return;
      active = (active + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % hits.length;
      [].forEach.call(box.children, function(c, i){ c.setAttribute("aria-selected", String(i === active)); }); }
    else if(e.key === "Enter" && hits[active]){ e.preventDefault(); location.href = hits[active].u; }
    else if(e.key === "Escape"){ q.value = ""; render(); }
  });
  q.addEventListener("blur", function(){ setTimeout(function(){ box.hidden = true; q.setAttribute("aria-expanded", "false"); }, 150); });
  document.addEventListener("keydown", function(e){ if(e.key === "/" && !/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)){ e.preventDefault(); q.focus(); } });
}

var form = document.getElementById("td");
if(form){
  var about = new URLSearchParams(location.search).get("about");
  if(about) form.subject.value = about;
  form.addEventListener("submit", function(e){
    e.preventDefault();
    var err = form.querySelector(".form-err"), d = new FormData(form), get = function(k){ return (d.get(k) || "").toString().trim(); };
    var missing = !get("name") ? "your name" : !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(get("email")) ? "a valid email address"
      : !get("subject") ? "which person or production" : !d.get("ok") ? "your confirmation that the information is accurate" : "";
    if(missing){ err.textContent = "Please add " + missing + "."; err.hidden = false; return; }
    err.hidden = true;
    var out = document.getElementById("td-result"), btn = form.querySelector("button[type=submit]");
    var rec = {name:get("name"), email:get("email"), who:get("who"), action:get("action"), subject:get("subject"), details:get("details"),
               page:location.pathname, website:get("website")};
    if(ENDPOINT){
      btn.disabled = true; btn.textContent = "Sending…";
      fetch(ENDPOINT, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(rec)})
        .then(function(r){ return r.json().then(function(j){ if(!r.ok || !j.ok) throw new Error(j.error || r.status); }); })
        .then(function(){
          form.reset(); out.innerHTML = "";
          var ok = document.createElement("div"); ok.className = "note ok";
          ok.innerHTML = "<b>Request received.</b> We'll reply to <span></span> within one month.";
          ok.querySelector("span").textContent = rec.email; out.appendChild(ok); out.scrollIntoView({block:"nearest"});
        }, function(){ emailFallback(rec, "We couldn't send it from this page just now."); })
        .then(function(){ btn.disabled = false; btn.textContent = "Send request"; });
    } else emailFallback(rec, "");
  });
  function emailFallback(rec, why){
    var get = function(k){ return rec[k] || ""; };
    var body = "Request: " + get("action") + "\nAbout: " + get("subject") + "\nFrom: " + get("name") + " (" + get("who") + ")\nReply to: " + get("email") + "\n\n" + get("details");
    var out = document.getElementById("td-result"); out.innerHTML = "";
    var note = document.createElement("div"); note.className = "note";
    note.innerHTML = "<p style=\"margin:0 0 10px\"><b>One more step.</b> " + (why ? why + " " : "") + "Send this to " + CONTACT + " from your email and we'll reply within one month.</p>";
    var ta = document.createElement("textarea"); ta.className = "td-copy"; ta.rows = 7; ta.readOnly = true; ta.value = body; ta.setAttribute("aria-label", "Your request");
    var row = document.createElement("p"); row.style.cssText = "display:flex;flex-wrap:wrap;gap:10px;margin:10px 0 0";
    var mail = document.createElement("a"); mail.className = "btn primary"; mail.textContent = "Open in email app";
    mail.href = "mailto:" + CONTACT + "?subject=" + encodeURIComponent(get("action") + ": " + get("subject")) + "&body=" + encodeURIComponent(body);
    var copy = document.createElement("button"); copy.type = "button"; copy.className = "btn"; copy.textContent = "Copy request";
    copy.onclick = function(){ (navigator.clipboard ? navigator.clipboard.writeText(body) : Promise.reject()).then(function(){ copy.textContent = "Copied"; }, function(){ ta.select(); copy.textContent = "Selected: press copy"; }); };
    row.appendChild(mail); row.appendChild(copy); note.appendChild(ta); note.appendChild(row); out.appendChild(note);
    out.scrollIntoView({block:"nearest"});
  }
}
})();
