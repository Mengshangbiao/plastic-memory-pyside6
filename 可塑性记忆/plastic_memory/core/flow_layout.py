"""Lay out story nodes in rows that reverse direction at the canvas width."""

from collections import deque

from plastic_memory.constants import NODE_H, NODE_W


DEFAULT_FLOW_WIDTH = 1120
FLOW_MARGIN = 36
FLOW_COLUMN_STEP = NODE_W + 76
FLOW_BRANCH_STEP = NODE_H + 38
FLOW_ROW_GAP = NODE_H + 92


def flow_positions(node_ids, edges, *, width=DEFAULT_FLOW_WIDTH, top=0.0):
    """Return disjoint positions, preserving the input order within each branch."""
    outgoing = {nid: [] for nid in node_ids}
    destinations = set()
    for source, target in edges:
        if source in outgoing and target in outgoing:
            outgoing[source].append(target)
            destinations.add(target)

    # Start with nodes that have no incoming edges. Visit any remaining cycle
    # or disconnected section as well, using the saved node order for ties.
    order = [nid for nid in outgoing if nid not in destinations] + list(outgoing)
    seen = set()
    layers = []
    for root in order:
        if root in seen:
            continue
        seen.add(root)
        queue = deque([(root, 0)])
        component_layers = []
        while queue:
            nid, depth = queue.popleft()
            if depth == len(component_layers):
                component_layers.append([])
            component_layers[depth].append(nid)
            for target in outgoing[nid]:
                if target not in seen:
                    seen.add(target)
                    queue.append((target, depth + 1))
        layers.extend(component_layers)

    columns = max(1, 1 + (int(width) - NODE_W - 2 * FLOW_MARGIN) // FLOW_COLUMN_STEP)
    columns = min(columns, max(1, len(layers)))
    half = (columns - 1) * FLOW_COLUMN_STEP / 2
    positions = {}
    for row, start in enumerate(range(0, len(layers), columns)):
        groups = layers[start:start + columns]
        height = (max(map(len, groups)) - 1) * FLOW_BRANCH_STEP
        for column, group in enumerate(groups):
            x = column * FLOW_COLUMN_STEP - half
            if row % 2:
                x = -x
            offset = (height - (len(group) - 1) * FLOW_BRANCH_STEP) / 2
            for index, nid in enumerate(group):
                positions[nid] = (x, top + offset + index * FLOW_BRANCH_STEP)
        top += height + FLOW_ROW_GAP
    return positions


def appended_flow_positions(nodes, node_ids, edges, *, width=DEFAULT_FLOW_WIDTH):
    top = max((node["y"] for node in nodes.values()), default=-FLOW_ROW_GAP) + FLOW_ROW_GAP
    return flow_positions(node_ids, edges, width=width, top=top)
