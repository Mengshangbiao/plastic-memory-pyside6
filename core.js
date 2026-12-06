/* Shared story rules; usable by the browser and Node's test runner. */
(function (root) {
  "use strict";
  const clone = value => JSON.parse(JSON.stringify(value));
  const kindPrefix = {"开幕":"START","事件":"E","结局":"END","选项":"O","乱数选择":"R"};
  class Story {
    constructor(data, random = Math.random) {
      this.data = data;
      this.nodes = new Map(data.nodes.map(n => [n.id, n]));
      this.random = random;
      this.start = data.nodes.find(n => n.type === "开幕").id;
      this.history = new Set();
    }
    outs(id) { return this.data.edges.filter(e => e.from === id).map(e => e.to).filter(id => this.nodes.has(id)); }
    tag(id) { return `${kindPrefix[this.nodes.get(id).type]}:${id}`; }
    resolve(id) {
      const seen = new Set();
      while (id && this.nodes.has(id)) {
        if (seen.has(id)) throw new Error("剧情的自动跳转形成循环，请在编辑器检查连线。");
        seen.add(id);
        const node = this.nodes.get(id), outs = this.outs(id);
        if (node.type === "选项") id = outs[0];
        else if (node.type === "乱数选择") {
          const targets = outs.filter(i => ["事件","结局"].includes(this.nodes.get(i).type));
          id = targets[Math.min(targets.length - 1, Math.floor(this.random() * targets.length))];
        } else return id;
      }
      return null;
    }
    choices(id) {
      return this.outs(id).filter(i => this.nodes.get(i).type === "选项")
        .sort((a,b) => this.nodes.get(a).label < this.nodes.get(b).label ? -1 : this.nodes.get(a).label > this.nodes.get(b).label ? 1 : 0);
    }
    visible(id) {
      const requirements = this.data.web.requirements[id] || [];
      return requirements.every(i => i !== null && this.history.has(this.tag(i)));
    }
    next(id) {
      const choices = this.choices(id);
      if (choices.length) {
        const visible = choices.filter(i => this.visible(i));
        if (visible.length) return {choices:visible, question:choices.map(i => this.nodes.get(i).choice_text).find(s => (s || "").trim()) || ""};
      }
      return {target:this.outs(id).find(i => this.nodes.get(i).type !== "选项") || null};
    }
    bgm(id, index) {
      const node = this.nodes.get(id);
      for (let i = index; i >= 0; i--) {
        const value = node.segments[i].bgm ?? "continue";
        if (value !== "continue") return value || "none";
      }
      return node.event_props?.bgm || "keep";
    }
    validateSave(save) {
      if (!save || save.game !== this.data.web.id || save.version !== 1) throw new Error("这份存档不属于当前网页游戏。");
      const node = this.nodes.get(save.node);
      const emptyChoices = node?.type === "事件" && !node.segments.length && save.at_choices === true && save.seg_index === 0 && this.choices(node.id).length > 0;
      if (!node || !["事件","结局"].includes(node.type) || !Number.isInteger(save.seg_index) || save.seg_index < 0 || (!emptyChoices && save.seg_index >= node.segments.length))
        throw new Error("存档中的剧情段落已不存在。");
      if (!Array.isArray(save.history) || save.history.some(t => typeof t !== "string") || typeof save.bgm !== "string") throw new Error("存档数据格式不正确。");
      return clone(save);
    }
  }
  function action(image) {
    const value = image.action ?? (image.start_button ? "start" : "none");
    return ["start","load","settings","exit"].includes(value) ? value : "none";
  }
  function state(image) { return {x:Number(image.x)||0,y:Number(image.y)||0,w:Number(image.w)||0,h:Number(image.h)||0,rot:Number(image.rot)||0,opacity:image.opacity ?? 1}; }
  function target(from, motion) {
    const to = {...from};
    if (motion.kind === "隐藏") to.opacity = motion.to_op ?? 0;
    else if (motion.kind !== "差分") {
      if (motion.loop && motion.rel) {
        for (const k of ["x","y","rot"]) to[k] += Number(motion.rel[k]) || 0;
        to.w *= motion.rel.sw ?? 1; to.h *= motion.rel.sh ?? 1;
      } else for (const k of ["x","y","w","h","rot"]) if (motion.to?.[k] !== undefined) to[k] = Number(motion.to[k]);
    }
    return to;
  }
  const api = {Story, action, state, target, clone};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.PlasticCore = api;
})(typeof window !== "undefined" ? window : globalThis);
