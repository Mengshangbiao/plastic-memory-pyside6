/* Offline-first visual novel player. All content is loaded from local scripts. */
(function () {
  "use strict";
  const C = window.PlasticCore, data = window.PLASTIC_GAME;
  const $ = id => document.getElementById(id);
  if (!C || !data) { $("game-title").textContent = "网页游戏文件不完整，请重新导出。"; $("enter").disabled = true; return; }
  const story = new C.Story(data), canvas = $("scene"), ctx = canvas.getContext("2d");
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const namespace = "plastic-memory:web:" + data.web.id;
  let toastUntil = 0, started = false;
  function toast(text, duration = 3200) { $("toast").textContent = text; $("toast").hidden = false; toastUntil = performance.now() + duration; }
  function read(key, fallback) { try { return JSON.parse(localStorage.getItem(namespace + ":" + key)) ?? fallback; } catch { return fallback; } }
  function write(key, value) {
    try { localStorage.setItem(namespace + ":" + key, JSON.stringify(value)); return true; }
    catch { toast("浏览器未允许保存数据，请使用「导出存档」保留进度。", 5500); return false; }
  }
  const settings = Object.assign({volume:70,text_speed:50}, read("settings", {}));
  for (const key of ["volume","text_speed"]) settings[key] = Math.max(0, Math.min(100, Number(settings[key]) || 0));
  function url(cat, name) {
    const relative = data.web.assets[cat + "/" + name];
    return relative ? relative.split("/").map(encodeURIComponent).join("/") : "";
  }
  const imageCache = new Map(), missing = new Set();
  function missingAsset(cat, name) {
    const key = cat + "/" + name;
    if (!missing.has(key)) { missing.add(key); toast("素材无法加载：" + name + "，请检查导出文件是否完整。", 5000); }
  }
  function image(cat, name) {
    if (!name) return null;
    const key = cat + "/" + name;
    if (!imageCache.has(key)) {
      const source = url(cat, name), img = new Image();
      imageCache.set(key, img);
      img.onerror = () => missingAsset(cat, name);
      if (source) img.src = source; else missingAsset(cat, name);
    }
    const img = imageCache.get(key);
    return img.complete && img.naturalWidth ? img : null;
  }
  // 手机浏览器对 <audio> 的并发解码和自动播放限制很不稳定（华为浏览器尤其明显：
  // BGM、语音、点击音互相抢解码器，听着像“偶尔响一下”）。这里统一走 Web Audio：
  // 一个 AudioContext 混音，BGM/语音/音效互不打断，第一次触摸解锁后就能稳定播放。
  const audio = {
    ctx:null, master:null, buffers:new Map(), bgmNode:null, bgmName:"", voiceNode:null,
    effects:new Set(), _bgmToken:0, _voiceToken:0, _unlocked:false, _warned:false,
    ensure() {
      if (!this.ctx) {
        const Ctx = window.AudioContext || window.webkitAudioContext;
        if (!Ctx) return null;
        this.ctx = new Ctx();
        this.master = this.ctx.createGain();
        this.master.gain.value = settings.volume / 100;
        this.master.connect(this.ctx.destination);
      }
      if (this.ctx.state === "suspended") this.ctx.resume().catch(() => {});
      return this.ctx;
    },
    async unlock() {
      const ctx = this.ensure();
      if (!ctx) return;
      try {
        await ctx.resume();
        if (!this._primed) {
          this._primed = true;
          const buffer = ctx.createBuffer(1, 1, 22050);
          const source = ctx.createBufferSource();
          source.buffer = buffer; source.connect(this.master); source.start(0);
        }
      } catch (_) {}
      this._unlocked = true;
      // 解锁前已经开始但没出声的 BGM，补一次。
      if (this.bgmName && !this.bgmNode) this.setBgm(this.bgmName, true);
    },
    async buffer(cat, name, cache = true) {
      const key = cat + "/" + name;
      if (cache && this.buffers.has(key)) return this.buffers.get(key);
      const ctx = this.ensure();
      const source = url(cat, name);
      if (!ctx || !source) { if (name) missingAsset(cat, name); return null; }
      try {
        const response = await fetch(source);
        if (!response.ok) throw new Error(String(response.status));
        const buffer = await ctx.decodeAudioData(await response.arrayBuffer());
        if (cache) this.buffers.set(key, buffer);
        return buffer;
      } catch (_) {
        showSoundUnlock();
        if (!this._warned) { this._warned = true; toast("音频加载失败：" + name, 3200); }
        return null;
      }
    },
    start(buffer, { loop = false, volume = 1 } = {}) {
      if (!buffer || !this.ensure()) return null;
      const source = this.ctx.createBufferSource();
      source.buffer = buffer; source.loop = loop;
      const gain = this.ctx.createGain();
      gain.gain.value = volume;
      source.connect(gain); gain.connect(this.master);
      source.start(0);
      return { source, gain };
    },
    stopNode(node) {
      if (!node) return;
      try { node.source.stop(); } catch (_) {}
      try { node.source.disconnect(); node.gain.disconnect(); } catch (_) {}
    },
    stopBgm() { this.stopNode(this.bgmNode); this.bgmNode = null; },
    stopVoice() { this.stopNode(this.voiceNode); this.voiceNode = null; },
    setBgm(name, force = false) {
      name = !name || name === "none" ? "" : name;
      if (name === this.bgmName && this.bgmNode && !force) return;
      this.bgmName = name;
      const token = ++this._bgmToken;
      this.stopBgm();
      if (!name) return;
      this.buffer("bgm", name, true).then(buffer => {
        if (token !== this._bgmToken || this.bgmName !== name) return;
        this.bgmNode = this.start(buffer, { loop: true });
      });
    },
    say(name) {
      const token = ++this._voiceToken;
      this.stopVoice();
      if (!name) return;
      this.buffer("voice", name, false).then(buffer => {
        if (token !== this._voiceToken) return;
        this.voiceNode = this.start(buffer);
      });
    },
    effect(cat, name) {
      if (!name) return;
      this.buffer(cat, name, true).then(buffer => {
        const node = this.start(buffer);
        if (!node) return;
        this.effects.add(node);
        const remove = () => { this.effects.delete(node); this.stopNode(node); };
        node.source.addEventListener("ended", remove);
        if (this.effects.size > 8) { const old = this.effects.values().next().value; this.effects.delete(old); this.stopNode(old); }
      });
    },
    stop() {
      ++this._bgmToken; ++this._voiceToken;
      this.bgmName = ""; this.stopBgm(); this.stopVoice();
      for (const node of this.effects) this.stopNode(node);
      this.effects.clear();
    },
    volume() { if (this.master) this.master.gain.value = settings.volume / 100; }
  };
  const soundUnlockButton = $("sound-unlock");
  function showSoundUnlock() { if (soundUnlockButton) soundUnlockButton.hidden = false; }
  if (soundUnlockButton) {
    soundUnlockButton.addEventListener("click", async () => {
      await audio.unlock();
      soundUnlockButton.hidden = true;
      audio.effect("click", "ui_click.wav");
    });
  }
  document.addEventListener("pointerdown", () => { if (!audio._unlocked) audio.unlock(); }, { passive: true });
  if (location.search.includes("debug=1")) {
    const box = document.createElement("div");
    box.style.cssText = "position:fixed;left:8px;bottom:8px;z-index:999999;background:#000c;color:#9fe;padding:4px 8px;font:12px monospace;border-radius:4px";
    document.body.appendChild(box);
    setInterval(() => {
      box.textContent = `ctx=${audio.ctx ? audio.ctx.state : "none"} bgm=${audio.bgmName || "-"} node=${audio.bgmNode ? "on" : "off"} buf=${audio.buffers.size} voice=${audio.voiceNode ? "on" : "off"}`;
    }, 400);
  }
  const palettes = {
    SAKURA:{panel:"rgba(251,243,245,.96)",border:"#e8899e",text:"#3e2f35",button:"#fffffff8",buttonText:"#8e3f55",hover:"#f6c6d3"},
    night:{panel:"rgba(10,12,16,.76)",border:"#c09a5e",text:"#ffffff",button:"#1e202aeb",buttonText:"#e8d8b8",hover:"#464254"},
    paper:{panel:"rgba(250,246,238,.92)",border:"#c9b38c",text:"#4a3a30",button:"#fcfaf4f0",buttonText:"#7a5c3a",hover:"#f3ead6"}
  };
  function skin(element, key, button = false) {
    key = key || "SAKURA";
    const p = palettes[key] || palettes.SAKURA;
    element.style.setProperty("--panel", button ? p.button : p.panel);
    element.style.setProperty("--border", p.border);
    element.style.setProperty("--text", button ? p.buttonText : p.text);
    element.style.setProperty("--hover", p.hover);
    if (key.startsWith("img:")) {
      const source = url("item", key.slice(4));
      if (source) { element.style.backgroundImage = `url("${source}")`; element.style.setProperty("--text", "#e6e8eb"); }
    }
  }
  const ease = t => t < .5 ? 4*t*t*t : 1 - Math.pow(-2*t+2,3)/2;
  const mix = (a,b,t) => Object.fromEntries(Object.keys(a).map(k => [k, a[k] + ((b[k] ?? a[k]) - a[k])*t]));
  const appearMs = {fade:360,fly_left:420,fly_right:420,fly_up:420,fly_down:420,zoom:380,shake:520,bounce:620};
  function appearance(base, mode, t, exit = false) {
    const s = {...base}, k = 1 - ease(t);
    if (mode === "fade" || mode === "fade_out") s.opacity *= exit ? 1-t : t;
    if (mode.includes("left")) s.x -= 300 * k;
    if (mode.includes("right")) s.x += 300 * k;
    if (mode.includes("up")) s.y += (exit ? -170 : 170) * k;
    if (mode.includes("down")) s.y += (exit ? 170 : -170) * k;
    if (mode === "zoom" || mode === "zoom_out") { const z = exit ? t : .55+.45*ease(t); s.w *= z; s.h *= z; s.opacity *= t; }
    if (mode === "shake") s.x += Math.sin(t*Math.PI*6)*22*(1-t);
    if (mode === "bounce") s.y += 200*Math.abs(Math.cos(t*Math.PI*2.5))*(1-t);
    return s;
  }
  // 手动画圆角矩形：部分手机浏览器（旧 Safari / 微信内核）没有 roundRect，
  // 或对其参数类型极敏感，会抛 “cannot be converted to a sequence”。
  function roundedPath(ctx, x, y, w, h, r) {
    if (![x, y, w, h, r].every(Number.isFinite) || w <= 0 || h <= 0) return false;
    r = Math.max(0, Math.min(r, w / 2, h / 2));
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
    return true;
  }
  function keyed(images) {
    const counts = new Map();
    return images.map((img, i) => {
      const base = img.is_text ? "text:"+(img.ref || img.text) : (img.cat || "char")+":"+(img.is_button ? img.action+":"+img.text : img.asset);
      const count = counts.get(base) || 0; counts.set(base, count+1);
      return {img, key:base+"#"+count, z:(img.layer === "bg" ? 0 : 10)+i};
    });
  }
  class Stage {
    constructor() { this.items = new Map(); this.retired = []; this.bg = ""; this.blur = false; }
    clear() { this.items.clear(); this.retired = []; $("stage-buttons").replaceChildren(); }
    retain(images, instant = false) {
      const keys = new Set(keyed(images).map(i => i.key)), now = performance.now();
      for (const [key,item] of this.items) if (!keys.has(key)) {
        const mode = item.img.exit || "none";
        if (!instant && !reduced && mode !== "none") this.retired.push({...item, base:this.sample(item,now).state, retiredAt:now});
        item.button?.remove(); this.items.delete(key);
      }
    }
    set(images, instant = false, final = false) {
      const now = performance.now();
      for (const {key,img,z} of keyed(images)) {
        const previous = this.items.get(key), was = previous ? this.sample(previous,now) : null;
        const base = C.state(img), own = Object.hasOwn(img,"diff_replace");
        const asset = own ? (img.diff_replace ? {cat:img.diff_cat || img.cat,name:img.diff_replace} : {cat:img.cat,name:img.asset})
          : was?.asset || {cat:img.cat,name:img.asset};
        const entry = {img,base,asset,z,at:now,appear:previous || instant || reduced ? "none" : img.appear || "none",final};
        if (previous?.button) previous.button.remove();
        const action = C.action(img);
        if (action !== "none") {
          const button = document.createElement("button"); button.className = "stage-action";
          button.setAttribute("aria-label",img.text || {start:"开始游戏",load:"读取存档",settings:"游戏设置",exit:"退出游戏"}[action]);
          button.addEventListener("click", event => { event.stopPropagation(); if (player.phase !== "transition") player.action(action); });
          $("stage-buttons").append(button); entry.button = button;
        }
        this.items.set(key,entry);
        // 舞台按钮与文字由 canvas 直接绘制，不依赖素材图；
        // 旧工程会把按钮写成 asset:"start_btn" 这类不存在的名字，不能因此报缺图。
        if (!img.is_button && !img.is_text && asset.name) image(asset.cat,asset.name);
        for (const motion of img.motions || []) if (motion.replace) image(motion.cat || img.cat,motion.replace);
      }
    }
    sample(entry, now) {
      let state = {...entry.base}, asset = entry.asset, elapsed = now - entry.at, blend = null;
      if (entry.retiredAt !== undefined) {
        const t = Math.max(0,1-(now-entry.retiredAt)/420);
        return {state:appearance(state,entry.img.exit,t,true),asset};
      }
      const appear = appearMs[entry.appear] || 0;
      if (!entry.final && elapsed < appear) return {state:appearance(state,entry.appear,Math.max(0,elapsed/appear)),asset};
      elapsed -= appear;
      for (let index = 0; index < (entry.img.motions || []).length; index++) {
        const motion = entry.img.motions[index], duration = Math.max(motion.loop ? 60 : 30,Number(motion.dur)||500);
        const to = C.target(state,motion), nextAsset = motion.replace ? {cat:motion.cat || entry.img.cat,name:motion.replace} : asset;
        if (!entry.final && elapsed >= 0 && !entry.sounds?.has(index)) {
          (entry.sounds ||= new Set()).add(index);
          if (motion.sfx) audio.effect(url("sfx",motion.sfx) ? "sfx" : "click",motion.sfx);
        }
        if (motion.loop) {
          if (!entry.final) {
            const phase = (Math.max(0,elapsed)/duration)%2, t = (1-Math.cos(Math.PI*(phase > 1 ? 2-phase : phase)))/2;
            state = mix(state,to,t);
          }
          break;
        }
        if (!entry.final && elapsed < duration) {
          const t = Math.max(0,elapsed/duration);
          if (motion.kind === "差分") {
            if (asset.cat !== nextAsset.cat || asset.name !== nextAsset.name)
              blend = {from:asset,to:nextAsset,t:(1-Math.cos(Math.PI*t))/2};
          }
          else state = mix(state,to,motion.kind === "隐藏" ? t : ease(t));
          return {state,asset,blend};
        }
        state = to; asset = nextAsset; elapsed -= duration;
      }
      return {state,asset,blend};
    }
    finish() { for (const item of this.items.values()) item.final = true; this.retired = []; }
    settle() {
      // When advancing, a pending expression change has already reached its target.
      for (const item of this.items.values()) {
        const sample = this.sample(item,performance.now());
        item.asset = sample.blend?.to || sample.asset;
        item.base = sample.state; item.img = {...item.img,motions:[]}; item.at = performance.now(); item.appear = "none";
      }
    }
    draw(now) {
      ctx.clearRect(0,0,1600,900); ctx.fillStyle="#07080a"; ctx.fillRect(0,0,1600,900);
      const bg = image("bg",this.bg);
      if (bg) { ctx.save(); if (this.blur) ctx.filter="blur(12px)"; ctx.drawImage(bg,0,0,1600,900); ctx.restore(); }
      this.retired = this.retired.filter(item => now-item.retiredAt < 420);
      const items = [...this.items.values(),...this.retired].sort((a,b)=>a.z-b.z);
      for (const item of items) {
        const sample = this.sample(item,now), s = sample.state;
        if (item.button) {
          Object.assign(item.button.style,{left:(s.x-s.w/2)+"px",top:(s.y-s.h/2)+"px",width:Math.max(0,s.w)+"px",height:Math.max(0,s.h)+"px",transform:`rotate(${s.rot}deg)`,zIndex:String(item.z),pointerEvents:s.opacity>.02 && $("gate").hidden ? "auto" : "none"});
          item.button.disabled = s.opacity <= .02;
        }
        if (s.opacity <= .001 || s.w < 0 || s.h < 0) continue;
        ctx.save(); ctx.globalAlpha=Math.max(0,Math.min(1,s.opacity)); ctx.translate(s.x,s.y); ctx.rotate(s.rot*Math.PI/180);
        if (item.img.is_text) this.text(item.img,s);
        else if (item.img.is_button) {
          ctx.fillStyle="#151a23e8"; ctx.strokeStyle="#8fb4ff"; ctx.lineWidth=2;
          if (roundedPath(ctx, -s.w / 2, -s.h / 2, s.w, s.h, Math.min(14, s.h / 2))) { ctx.fill(); ctx.stroke(); }
          ctx.fillStyle="#e6e8eb"; ctx.font="28px 'Microsoft YaHei UI',sans-serif"; ctx.textAlign="center"; ctx.textBaseline="middle"; ctx.fillText(item.img.text || "按钮",0,0,s.w-28);
        } else if (sample.blend) {
          // Draw the outgoing and incoming images with complementary opacity.
          const from = image(sample.blend.from.cat,sample.blend.from.name), to = image(sample.blend.to.cat,sample.blend.to.name);
          if (to) { const alpha=ctx.globalAlpha; if (from) { ctx.globalAlpha=alpha*(1-sample.blend.t); ctx.drawImage(from,-s.w/2,-s.h/2,s.w,s.h); } ctx.globalAlpha=alpha*sample.blend.t; ctx.drawImage(to,-s.w/2,-s.h/2,s.w,s.h); }
          else if (from) ctx.drawImage(from,-s.w/2,-s.h/2,s.w,s.h);
        } else { const bitmap=image(sample.asset.cat,sample.asset.name); if (bitmap) ctx.drawImage(bitmap,-s.w/2,-s.h/2,s.w,s.h); }
        ctx.restore();
      }
    }
    text(img,s) {
      const lines=String(img.text || "").replace(/\r/g,"").split("\n"), size=Number(img.size)||96;
      ctx.font=`${size}px Smiley,sans-serif`; ctx.textAlign="center"; ctx.textBaseline="middle";
      const width=Math.max(1,...lines.map(line=>ctx.measureText(line).width)), height=size*1.16*lines.length;
      const scale=Math.min(s.w>0?s.w/width:1,s.h>0?s.h/height:1); ctx.scale(scale,scale);
      if (img.shadow_on !== false) { ctx.shadowColor=img.shadow_color || "#0000008c"; ctx.shadowOffsetX=Number(img.shadow_dx ?? 5); ctx.shadowOffsetY=Number(img.shadow_dy ?? 7); ctx.shadowBlur=2; }
      if (img.grad_on) { const gradient=ctx.createLinearGradient(0,-height/2,0,height/2); gradient.addColorStop(0,img.grad_from||"#fff"); gradient.addColorStop(1,img.grad_to||"#8fb4ff"); ctx.fillStyle=gradient; }
      else ctx.fillStyle=img.color || "#e6e8eb";
      lines.forEach((line,i)=>{ const y=(i-(lines.length-1)/2)*size*1.16; if (img.stroke_w>0) { ctx.lineWidth=img.stroke_w*2; ctx.strokeStyle=img.stroke_color||"#0b0d10"; ctx.lineJoin="round"; ctx.strokeText(line,0,y); } ctx.fillText(line,0,y); });
    }
  }
  const stage = new Stage();
  const player = {
    node:story.start,index:0,phase:"opening",history:[],auto:false,skip:false,fast:false,hidden:false,dialogue:null,typing:null,due:0,transition:null,
    reset() {
      this.transition=null; this.typing=null; this.due=0; this.auto=false; this.skip=false; this.hidden=false; this.history=[]; story.history.clear();
      audio.stop(); stage.clear(); stage.bg=""; stage.blur=false; $("veil").hidden=true; $("choices").replaceChildren(); $("dialogs").replaceChildren(); $("dialogs").hidden=false; $("ending").hidden=true;
      this.node=story.start; this.index=0; this.phase="opening";
      const images=story.nodes.get(story.start).open_stage?.images || [];
      stage.set(images); this.hasStart=images.some(img=>C.action(img)==="start"); this.sync();
      if (!this.hasStart) toast("点击画面空白处开始",5000);
    },
    action(action) {
      if (action === "start") { this.history=[]; story.history.clear(); this.goto(story.outs(story.start)[0]); }
      else if (action === "load") openSlots("load");
      else if (action === "settings") openSettings();
      else if (action === "exit") titlePrompt();
    },
    goto(id, hops=0) {
      if (hops > 500) throw new Error("连续空节点形成循环，请在编辑器检查剧情。");
      id=story.resolve(id); this.typing=null; this.due=0; $("choices").replaceChildren(); $("ending").hidden=true;
      if (!id) { this.phase="dead"; this.auto=false; this.skip=false; this.sync(); toast("剧情走到了没有后续的地方，可从菜单返回标题。",6000); return; }
      const node=story.nodes.get(id);
      if (node.type === "开幕") { this.reset(); return; }
      if (node.event_props?.blackout && !this.skip && !reduced) {
        this.phase="transition"; this.transition={id,at:performance.now(),entered:false,hops}; $("veil").hidden=false; $("veil").style.opacity="0";
      } else this.event(id,0,false,hops);
    },
    event(id,index=0,restoring=false,hops=0) {
      const node=story.nodes.get(id), ep=node.event_props || {};
      this.node=id; this.index=index; this.phase="text"; this.typing=null; this.due=0;
      $("dialogs").replaceChildren(); $("choices").replaceChildren(); $("ending").hidden=true;
      stage.settle();
      if (restoring) {
        stage.clear();
        for (const seg of node.segments.slice(0,index)) stage.set(seg.stage?.images || [],true,true);
      } else {
        stage.retain(node.segments[0]?.stage?.images || [],Boolean(this.transition)||this.skip);
        // A new event keeps the actor instance but resets its inherited expression.
        for (const item of stage.items.values()) item.asset={cat:item.img.cat,name:item.img.asset};
      }
      stage.bg=ep.bg || ""; stage.blur=Boolean(ep.blur);
      if (ep.click && !restoring) audio.effect("click",ep.click);
      if (ep.bgm && !restoring) audio.setBgm(ep.bgm);
      this.segment(hops);
    },
    segment(hops=0) {
      const node=story.nodes.get(this.node), seg=node.segments[this.index];
      if (!seg) { this.advance(hops+1); return; }
      this.phase="text"; this.due=0; this.typing=null;
      const bgm=story.bgm(this.node,this.index);
      if (bgm==="none") audio.setBgm(""); else if (bgm!=="keep") audio.setBgm(bgm);
      audio.say(this.skip ? "" : seg.voice);
      stage.settle(); stage.set(seg.stage?.images || [],Boolean(this.transition)||this.skip);
      for (const panel of [...$("dialogs").children]) {
        const rule=panel.disappear;
        if (rule==="next" || (Number.isInteger(rule) && this.index+1>=rule) || panel.dataset.default) panel.remove();
      }
      const spec=seg.dlg?.use ? seg.dlg : null;
      if (spec) for (const panel of [...$("dialogs").children]) if (panel.dataset.default) panel.remove();
      const panel=this.makeDialogue(spec); this.dialogue=panel;
      const name=seg.char || "旁白";
      panel.querySelector(".speaker").textContent=name==="旁白" ? "" : name;
      panel.querySelector(".speaker").style.color=data.characters.find(c=>c.name===name)?.color || "";
      const text=panel.querySelector(".line"); text.style.fontSize=(Number(seg.font_size)||34)+"px";
      this.history.push({name,text:seg.text || ""});
      if (this.history.length>1000) this.history.shift();
      this.typing={characters:Array.from(seg.text || ""),shown:0,at:performance.now(),speed:seg.text_speed ?? settings.text_speed,text};
      $("dialogs").hidden=this.hidden;
      if (this.skip || this.typing.characters.length===0) this.finishText();
      this.sync();
    },
    makeDialogue(spec) {
      const panel=document.createElement("div"); panel.className="dialogue";
      panel.disappear=spec?.disappear ?? "next";
      if (!spec) { panel.dataset.default="true"; for (const previous of [...$("dialogs").children]) if (previous.dataset.default) previous.remove(); }
      Object.assign(panel.style,{left:(spec?.x ?? 70)+"px",top:(spec?.y ?? 664)+"px",width:(spec?.w ?? 1460)+"px",height:(spec?.h ?? 196)+"px"});
      skin(panel,data.skin.dialog);
      if (spec) {
        panel.style.setProperty("--panel",spec.fill || "#141820"); panel.style.setProperty("--border",spec.border || "#5c8dff"); panel.style.setProperty("--text",spec.text_color || "#e6e8eb"); panel.style.backgroundImage="none";
        if (spec.asset?.name) { const source=url(spec.asset.cat,spec.asset.name); if (source) panel.style.backgroundImage=`url("${source}")`; }
        if (!reduced && !this.skip) {
          const mode=spec.appear || "none", frames=[{opacity:0},{opacity:1}];
          if (mode.startsWith("fly_")) { const offset={fly_left:"translateX(-300px)",fly_right:"translateX(300px)",fly_up:"translateY(170px)",fly_down:"translateY(-170px)"}[mode]; frames[0]={transform:offset}; frames[1]={transform:"none"}; }
          if (mode==="zoom") { frames[0]={opacity:0,transform:"scale(.55)"}; frames[1]={opacity:1,transform:"none"}; }
          if (mode!=="none") panel.animate(frames,{duration:appearMs[mode]||360,easing:"ease-out"});
        }
      }
      const speaker=document.createElement("div"); speaker.className="speaker";
      const line=document.createElement("div"); line.className="line";
      const hint=document.createElement("div"); hint.className="hint"; hint.textContent="▾"; hint.hidden=true;
      panel.append(speaker,line,hint); $("dialogs").append(panel); return panel;
    },
    finishText() {
      if (!this.typing) return;
      const typed=this.typing; typed.shown=typed.characters.length; typed.text.textContent=typed.characters.join(""); this.typing=null;
      this.dialogue?.querySelector(".hint").removeAttribute("hidden");
      const node=story.nodes.get(this.node);
      if (node.type==="结局" && this.index===node.segments.length-1) this.ending();
      else this.schedule();
    },
    ending() { this.phase="ending"; this.auto=false; this.skip=false; this.due=0; stage.finish(); $("ending").hidden=false; this.sync(); },
    advance(hops=0) {
      this.due=0;
      const node=story.nodes.get(this.node);
      if (this.index+1<node.segments.length) { this.index++; this.segment(hops); return; }
      if (node.type==="结局") { this.ending(); return; }
      const next=story.next(this.node);
      if (next.choices) {
        this.phase="choices"; this.auto=false; this.skip=false; this.typing=null; audio.say(""); $("dialogs").replaceChildren(); $("dialogs").hidden=false;
        const question=this.makeDialogue(null); question.querySelector(".line").textContent=next.question;
        const choices=$("choices"); choices.replaceChildren();
        choices.style.justifyContent=next.choices.length<=4 ? "center" : "flex-start";
        for (const id of next.choices) {
          const button=document.createElement("button"); button.className="choice"; button.textContent=story.nodes.get(id).btn_text || story.tag(id); skin(button,data.skin.choice,true);
          button.addEventListener("click",event=>{ event.stopPropagation(); if (this.phase!=="choices") return; story.history.add(story.tag(id)); audio.effect("click",node.event_props?.click); this.goto(story.outs(id)[0]); }); choices.append(button);
        }
        this.sync();
      } else this.goto(next.target,hops);
    },
    click() {
      if (!started || $("modal").open || this.transition) return;
      if (this.hidden) { this.hidden=false; $("dialogs").hidden=false; this.sync(); return; }
      if (this.phase==="opening") { if (!this.hasStart) this.action("start"); }
      else if (this.phase==="text") { if (this.typing) this.finishText(); else this.advance(); }
    },
    schedule() { this.due=this.phase==="text" && !this.typing && (this.auto || this.skip) ? performance.now()+(this.skip?90:this.fast?500:1000) : 0; },
    toggle(key) {
      if (!["text"].includes(this.phase) && ["auto","skip"].includes(key)) return;
      this[key]=!this[key];
      if (key==="auto" && this.auto) this.skip=false;
      if (key==="skip" && this.skip) { this.auto=false; this.finishText(); stage.finish(); }
      if (key==="hidden") $("dialogs").hidden=this.hidden;
      this.schedule(); this.sync();
    },
    sync() { for (const [tool,key] of [["auto","auto"],["skip","skip"],["fast","fast"],["hide","hidden"]]) document.querySelector(`[data-tool=${tool}]`).setAttribute("aria-pressed",String(this[key])); },
    snapshot() {
      if (!["text","ending","choices"].includes(this.phase)) throw new Error("进入剧情后才能存档。");
      const node=story.nodes.get(this.node);
      if (!node.segments.length && this.phase!=="choices") throw new Error("这个节点没有可保存的剧情段落。");
      return {version:1,game:data.web.id,node:this.node,seg_index:Math.max(0,Math.min(this.index,node.segments.length-1)),history:[...story.history],bgm:audio.bgmName,at_choices:this.phase==="choices",ending_complete:this.phase==="ending",ts:new Date().toLocaleString(),where:this.phase==="choices"?`${node.label} · 选择前`:`${node.label} · 第 ${this.index+1} 段`};
    },
    load(raw) {
      const save=story.validateSave(raw);
      this.transition=null; $("veil").hidden=true; this.auto=false; this.skip=false; this.hidden=false; $("dialogs").hidden=false; this.history=[];
      audio.stop(); audio.setBgm(save.bgm); story.history=new Set(save.history);
      this.event(save.node,save.seg_index,true);
      if (save.at_choices === true && this.phase !== "choices") {
        this.typing=null; stage.finish(); this.index=Math.max(0,story.nodes.get(save.node).segments.length-1); this.advance();
      }
      if (save.ending_complete && story.nodes.get(save.node).type==="结局" && save.seg_index===story.nodes.get(save.node).segments.length-1) this.finishText();
      this.sync();
    },
    tick(now) {
      if (this.transition) {
        const tr=this.transition, elapsed=now-tr.at;
        $("veil").style.opacity=String(elapsed<240?elapsed/240:Math.max(0,1-(elapsed-300)/240));
        if (elapsed>=240 && !tr.entered) { tr.entered=true; this.event(tr.id,0,false,tr.hops); }
        if (elapsed>=540) { this.transition=null; $("veil").hidden=true; this.schedule(); }
      }
      if (this.typing && !$("modal").open && !document.hidden) {
        const typed=this.typing, speed=Math.min(100,Number(typed.speed)+(this.fast?50:0)), interval=Math.max(5,120-speed*1.15);
        const shown=Math.min(typed.characters.length,typed.shown+Math.floor((now-typed.at)/interval));
        if (shown!==typed.shown) { typed.text.textContent=typed.characters.slice(0,shown).join(""); typed.at=now; typed.shown=shown; }
        if (shown===typed.characters.length) this.finishText();
      } else if (this.typing) this.typing.at=now;
      if (this.due && now>=this.due && !this.transition) {
        if ($("modal").open || document.hidden || this.hidden) this.due=now+300;
        else if (this.phase==="text") { this.due=0; this.advance(); }
      }
    }
  };
  function openModal(title) {
    player.skip=false; player.sync(); $("modal-title").textContent=title; $("modal-body").replaceChildren();
    if (!$("modal").open) $("modal").showModal();
    return $("modal-body");
  }
  function closeModal() { $("modal").close(); $("viewport").focus({preventScroll:true}); player.schedule(); }
  function makeButton(text, callback) { const button=document.createElement("button"); button.textContent=text; button.addEventListener("click",callback); return button; }
  const memorySlots=new Map();
  function getSlot(slot) { return memorySlots.get(slot) || read("slot"+slot,null); }
  function download(save) {
    const blob=new Blob([JSON.stringify(save,null,2)],{type:"application/json"}), object=URL.createObjectURL(blob), anchor=document.createElement("a");
    anchor.href=object; anchor.download=data.web.title+"_存档.json"; anchor.click(); setTimeout(()=>URL.revokeObjectURL(object),10000);
  }
  function openSlots(mode) {
    const body=openModal(mode==="save"?"保存进度":"读取存档");
    for (let slot=1;slot<=3;slot++) {
      const save=getSlot(slot), button=makeButton(`存档槽 ${slot}\n${save ? (save.where || "未知位置")+"\n"+(save.ts || "") : "空存档"}`,()=>{
        try {
          if (mode==="save") {
            if (save) { const confirmBody=openModal("覆盖存档"); const message=document.createElement("p"); message.textContent=`覆盖存档槽 ${slot} 的已有进度？`; confirmBody.append(message,makeButton("确认覆盖",()=>storeSlot(slot)),makeButton("返回",()=>openSlots(mode))); }
            else storeSlot(slot);
          } else { player.load(save); closeModal(); toast("已读取存档槽 "+slot); }
        } catch (error) { toast(error.message,5000); }
      });
      button.className="slot"; button.disabled=mode==="load" && !save; body.append(button);
    }
    body.append(makeButton("导出当前进度",()=>{ try { download(player.snapshot()); } catch(error) { toast(error.message); } }));
    body.append(makeButton("导入存档文件",()=>{
      const input=document.createElement("input"); input.type="file"; input.accept=".json,application/json";
      input.addEventListener("change",async()=>{
        const file=input.files[0]; if (!file) return;
        if (file.size>1024*1024) { toast("存档文件过大，无法读取。"); return; }
        try { player.load(JSON.parse(await file.text())); closeModal(); toast("存档已导入，可保存到浏览器存档槽。"); }
        catch(error) { toast("导入失败："+error.message,5000); }
      }); input.click();
    }));
    const help=document.createElement("p"); help.className="muted"; help.textContent="存档保存在当前浏览器。移动本地游戏或清理浏览器数据前，请导出 JSON 备份。"; body.append(help);
  }
  function storeSlot(slot) {
    try { const save=player.snapshot(); const persisted=write("slot"+slot,save); memorySlots.set(slot,save); closeModal(); if (persisted) toast("已保存到存档槽 "+slot); }
    catch(error) { toast(error.message); }
  }
  function openSettings() {
    const body=openModal("游戏设置");
    for (const [key,title] of [["volume","音量"],["text_speed","文字速度"]]) {
      const label=document.createElement("label"); label.className="setting";
      const caption=document.createElement("span"); caption.textContent=title+" "+settings[key];
      const input=document.createElement("input"); input.type="range"; input.min="0"; input.max="100"; input.value=settings[key];
      input.addEventListener("input",()=>{ settings[key]=Number(input.value); caption.textContent=title+" "+settings[key]; audio.volume(); if (key==="text_speed" && player.typing) player.typing.speed=settings[key]; });
      input.addEventListener("change",()=>write("settings",settings)); label.append(caption,input); body.append(label);
    }
    body.append(makeButton(document.fullscreenElement?"退出全屏":"全屏游玩",async()=>{
      try { if (document.fullscreenElement) await document.exitFullscreen(); else if (document.documentElement.requestFullscreen) await document.documentElement.requestFullscreen(); else toast("此浏览器暂不支持全屏，可横屏游玩。"); }
      catch { toast("浏览器没有允许全屏，请横屏游玩。"); }
    }));
    const help=document.createElement("p"); help.className="muted"; help.textContent="空格 / 回车：推进　A：自动　F：倍速　H：隐藏　↑：历史　Ctrl+S / Ctrl+L：存读档"; body.append(help);
  }
  function openHistory() {
    const body=openModal("历史对话");
    if (!player.history.length) { const empty=document.createElement("p"); empty.textContent="还没有读过的对话。"; body.append(empty); }
    for (const entry of player.history.slice(-100)) {
      const line=document.createElement("div"); line.className="history-entry"; const name=document.createElement("strong"); name.textContent=entry.name;
      const text=document.createElement("div"); text.textContent=entry.text; line.append(name,text); body.append(line);
    }
    $("modal").scrollTop=$("modal").scrollHeight;
  }
  function titlePrompt() {
    const body=openModal("返回标题"); const p=document.createElement("p"); p.textContent="返回标题会结束本次游玩，请先保存需要保留的进度。";
    body.append(p,makeButton("返回标题",()=>{ closeModal(); player.reset(); }),makeButton("继续游玩",closeModal));
  }
  function resize() { const scale=Math.min(innerWidth/1600,innerHeight/900); $("stage").style.transform=`scale(${scale})`; }
  addEventListener("resize",resize); resize();
  // 16:9 游戏在竖屏手机上只有一条窄缝，先引导横屏；能锁就锁，不能锁就提示手动旋转。
  const rotateGate=$("rotate");
  let rotateSkipped=false;
  try { rotateSkipped=sessionStorage.getItem("pm-rotate-skip")==="1"; } catch(_) {}
  const isPortrait=()=>innerHeight>innerWidth;
  function syncRotate(){
    if(!isPortrait()){ rotateGate.hidden=true; return; }
    rotateGate.hidden=rotateSkipped;
    const ios=/iPhone|iPad|iPod/i.test(navigator.userAgent);
    $("rotate-tip").textContent=ios
      ? "iPhone / iPad：请先在控制中心关闭「竖屏锁定」，再把手机横过来。"
      : "点「全屏横屏」后，浏览器会尝试锁定横屏；若没反应，请手动旋转手机。";
  }
  async function enterLandscape(){
    try{
      if(!document.fullscreenElement) await document.documentElement.requestFullscreen();
      if(screen.orientation&&screen.orientation.lock) await screen.orientation.lock("landscape");
    }catch(_){}
    setTimeout(syncRotate,450);
  }
  async function toggleFullscreen(){
    if(document.fullscreenElement){ try{ await document.exitFullscreen(); }catch(_){} setTimeout(syncRotate,300); return; }
    await enterLandscape();
  }
  $("rotate-enter").addEventListener("click",enterLandscape);
  $("rotate-skip").addEventListener("click",()=>{
    rotateSkipped=true;
    try{ sessionStorage.setItem("pm-rotate-skip","1"); }catch(_){}
    rotateGate.hidden=true;
  });
  addEventListener("orientationchange",()=>setTimeout(syncRotate,350));
  document.addEventListener("fullscreenchange",()=>setTimeout(syncRotate,350));
  syncRotate();
  $("enter").addEventListener("click",()=>{ started=true; $("gate").hidden=true; player.reset(); });
  $("viewport").addEventListener("click",()=>player.click());
  $("ending").addEventListener("click",event=>{ event.stopPropagation(); player.reset(); }); skin($("ending"),data.skin.choice,true);
  $("tools-toggle").addEventListener("click",()=>{ $("tools").hidden=!$("tools").hidden; $("tools-toggle").setAttribute("aria-expanded",String(!$("tools").hidden)); });
  $("tools").addEventListener("click",event=>{
    const tool=event.target.dataset.tool; if (!tool || !started) return;
    if (tool==="save" || tool==="load") openSlots(tool);
    else if (tool==="settings") openSettings(); else if (tool==="history") openHistory();
    else if (tool==="fullscreen") toggleFullscreen();
    else if (tool==="title") titlePrompt();
    else { player.toggle(tool==="hide"?"hidden":tool); $("viewport").focus({preventScroll:true}); }
  });
  $("modal-close").addEventListener("click",closeModal);
  $("modal").addEventListener("close",()=>player.schedule());
  document.addEventListener("keydown",event=>{
    if (!started || event.altKey || event.metaKey || event.target.matches("input,textarea,select")) return;
    if ($("modal").open) { if (event.key==="Escape") { event.preventDefault(); closeModal(); } return; }
    if (event.ctrlKey) { if (["s","l"].includes(event.key.toLowerCase())) { event.preventDefault(); openSlots(event.key.toLowerCase()==="s"?"save":"load"); } return; }
    if (event.target.matches("button") && [" ","Enter"].includes(event.key)) return;
    if ([" ","Enter"].includes(event.key)) { event.preventDefault(); player.click(); }
    else if (event.key.toLowerCase()==="a") player.toggle("auto");
    else if (event.key.toLowerCase()==="f") player.toggle("fast");
    else if (event.key.toLowerCase()==="h") player.toggle("hidden");
    else if (event.key==="ArrowUp") { event.preventDefault(); openHistory(); }
    else if (event.key==="Escape") titlePrompt();
  });
  let frameFailed=false;
  function frame(now) {
    try { if (started) player.tick(now); stage.draw(now); }
    catch(error) { if (!frameFailed) { frameFailed=true; console.error(error); toast("播放遇到问题："+error.message,10000); player.auto=false; player.skip=false; player.due=0; } }
    if (toastUntil && now>toastUntil) { $("toast").hidden=true; toastUntil=0; }
    requestAnimationFrame(frame);
  }
  $("game-title").textContent=data.web.title;
  // Warm the opening scene while the user reads the entry screen.
  // 按钮/文字是画出来的，不需要素材，旧工程的占位 asset 名不能触发缺图提示。
  for (const img of story.nodes.get(story.start).open_stage?.images || [])
    if (img.asset && !img.is_button && !img.is_text) image(img.cat,img.asset);
  requestAnimationFrame(frame);
})();
