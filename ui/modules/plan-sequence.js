// Shared deterministic execution stage ordering for Canvas, Step Stack, and Phone Timeline.
// Mirrors _topological_waves() in puma_canvas/engine/validator.py without mutating scenario state.

function defaultNodePhones(node) {
  if (!node) return [];
  if (node.kind === "blueprint") {
    const bound = Object.values(node.blueprint?.role_bindings || {}).filter(Boolean);
    return [...new Set(bound)];
  }
  return [...new Set([node.device_id, node.target_device_id].filter(Boolean))];
}

function nodeMatchesActiveRun(node, activeRun) {
  if (!activeRun?.nodes || !node) return false;
  if (node.kind === "blueprint") {
    const prefix = `${node.id}__`;
    return Object.entries(activeRun.nodes).some(([key, val]) => {
      const belongs = key === node.id || key.startsWith(prefix) || activeRun.node_meta?.[key]?.blueprint_node_id === node.id;
      return belongs && val?.state === "running";
    });
  }
  return activeRun.nodes[node.id]?.state === "running";
}

function runOrderIndex(node, activeRun) {
  const ordered = activeRun?.ordered_node_ids;
  if (!Array.isArray(ordered) || !ordered.length || !node) return -1;
  const direct = ordered.indexOf(node.id);
  if (direct >= 0) return direct;
  if (node.kind === "blueprint") {
    const prefix = `${node.id}__`;
    let best = -1;
    for (let i = 0; i < ordered.length; i++) {
      const k = ordered[i];
      if (k.startsWith(prefix) || activeRun?.node_meta?.[k]?.blueprint_node_id === node.id) {
        best = i;
        break;
      }
    }
    return best;
  }
  return -1;
}

export function computePlanSequence(nodes = [], edges = [], activeRun = null, getNodePhones = null) {
  const list = Array.isArray(nodes) ? nodes : [];
  const edgeList = Array.isArray(edges) ? edges : [];
  const phonesOf = typeof getNodePhones === "function" ? getNodePhones : defaultNodePhones;

  const byId = new Map();
  const origIdx = new Map();
  const indeg = new Map();
  const adj = new Map();
  const incoming = new Map();
  const outgoing = new Map();

  for (let i = 0; i < list.length; i++) {
    const n = list[i];
    if (!n?.id) continue;
    byId.set(n.id, n);
    origIdx.set(n.id, i);
    indeg.set(n.id, 0);
    adj.set(n.id, []);
    incoming.set(n.id, []);
    outgoing.set(n.id, []);
  }

  for (const e of edgeList) {
    const src = e?.from;
    const dst = e?.to;
    if (!src || !dst || src === dst || !byId.has(src) || !byId.has(dst)) continue;
    adj.get(src).push(dst);
    indeg.set(dst, (indeg.get(dst) || 0) + 1);
    const cond = e.condition || "always";
    incoming.get(dst).push({ fromId: src, condition: cond });
    outgoing.get(src).push({ toId: dst, condition: cond });
  }

  const compareWaveIds = (aId, bId) => {
    const a = byId.get(aId);
    const b = byId.get(bId);
    const ra = runOrderIndex(a, activeRun);
    const rb = runOrderIndex(b, activeRun);
    if (ra >= 0 && rb >= 0 && ra !== rb) return ra - rb;
    const ax = Number(a?.x ?? 0);
    const bx = Number(b?.x ?? 0);
    if (ax !== bx) return ax - bx;
    const ay = Number(a?.y ?? 0);
    const by = Number(b?.y ?? 0);
    if (ay !== by) return ay - by;
    return (origIdx.get(aId) ?? 0) - (origIdx.get(bId) ?? 0);
  };

  const stages = [];
  const nodeMeta = new Map();
  const visited = new Set();

  let ready = [...byId.keys()].filter((id) => (indeg.get(id) || 0) === 0).sort(compareWaveIds);
  while (ready.length) {
    const stageIdx = stages.length;
    const waveIds = [...ready];
    for (const id of waveIds) visited.add(id);
    const waveNodes = waveIds.map((id) => byId.get(id));
    stages.push({
      index: stageIdx,
      number: stageIdx + 1,
      nodeIds: waveIds,
      nodes: waveNodes,
      isParallel: waveIds.length > 1,
      isActive: false,
      inCycle: false,
    });
    for (const id of waveIds) {
      nodeMeta.set(id, { stageIndex: stageIdx, stageNumber: stageIdx + 1, inCycle: false });
    }
    const nextReady = [];
    for (const id of waveIds) {
      for (const nxt of adj.get(id) || []) {
        const rem = (indeg.get(nxt) || 0) - 1;
        indeg.set(nxt, rem);
        if (rem === 0) nextReady.push(nxt);
      }
    }
    ready = [...new Set(nextReady)].sort(compareWaveIds);
  }

  const cycleIds = [...byId.keys()].filter((id) => !visited.has(id)).sort(compareWaveIds);
  if (cycleIds.length) {
    const stageIdx = stages.length;
    stages.push({
      index: stageIdx,
      number: stageIdx + 1,
      nodeIds: cycleIds,
      nodes: cycleIds.map((id) => byId.get(id)),
      isParallel: cycleIds.length > 1,
      isActive: false,
      inCycle: true,
    });
    for (const id of cycleIds) {
      nodeMeta.set(id, { stageIndex: stageIdx, stageNumber: stageIdx + 1, inCycle: true });
    }
  }

  let globalOrder = 0;
  const perPhoneCounter = new Map();
  let activeStageIndex = -1;
  const byNode = {};

  for (const stage of stages) {
    let stageActive = false;
    for (const node of stage.nodes) {
      globalOrder += 1;
      const phones = phonesOf(node) || [];
      const perPhoneStep = {};
      for (const pid of phones) {
        const nextNum = (perPhoneCounter.get(pid) || 0) + 1;
        perPhoneCounter.set(pid, nextNum);
        perPhoneStep[pid] = nextNum;
      }
      if (nodeMatchesActiveRun(node, activeRun)) {
        stageActive = true;
      }
      const meta = nodeMeta.get(node.id);
      byNode[node.id] = {
        stageIndex: meta.stageIndex,
        stageNumber: meta.stageNumber,
        globalOrder,
        inCycle: meta.inCycle,
        phones,
        perPhoneStep,
        predecessors: [],
        successors: [],
      };
    }
    stage.isActive = stageActive;
    if (stageActive && activeStageIndex === -1) activeStageIndex = stage.index;
  }

  for (const [id, info] of Object.entries(byNode)) {
    info.predecessors = (incoming.get(id) || []).map((inc) => {
      const fromNode = byId.get(inc.fromId);
      const fromInfo = byNode[inc.fromId];
      return {
        fromId: inc.fromId,
        fromStage: fromInfo?.stageNumber || 1,
        fromPhones: fromInfo?.phones || [],
        fromLabel: fromNode?.label || inc.fromId,
        condition: inc.condition,
      };
    });
    info.successors = (outgoing.get(id) || []).map((out) => {
      const toInfo = byNode[out.toId];
      return {
        toId: out.toId,
        toStage: toInfo?.stageNumber || 1,
        toPhones: toInfo?.phones || [],
        condition: out.condition,
      };
    });
  }

  const orderedNodes = stages.flatMap((s) => s.nodes);
  return { stages, byNode, activeStageIndex, orderedNodes, hasCycle: cycleIds.length > 0 };
}
