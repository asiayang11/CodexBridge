"""Project a learning tree into flat, independent records for one model request."""


def _subtree(nodes, root):
    # Preorder, preserving creation order among siblings without a recursion limit.
    children = {}
    for key, node in nodes.items():
        children.setdefault(node["parent"], []).append(key)
    stack, seen = [root], set()
    while stack:
        key = stack.pop()
        if key in seen or key not in nodes:
            raise ValueError("学习分支不存在或形成循环")
        seen.add(key)
        yield nodes[key]
        stack.extend(reversed(children.get(key, ())))


def subtree_size(nodes, node_id):
    """Number of conversations in scope, including the starting conversation."""
    return sum(1 for _ in _subtree(nodes, node_id))


def _lineage(nodes, key):
    path, seen = [], set()
    while key:
        if key in seen or key not in nodes:
            raise ValueError("学习分支不存在或形成循环")
        seen.add(key)
        path.append(nodes[key])
        key = nodes[key]["parent"]
    return path[::-1]


def _records(node, relation, *, cutoff=None, summary=False):
    # Only immutable values leave the store. No metadata, job IDs or saved snapshots.
    boundary = summary and relation == "current"
    for msg in node["messages"]:
        if msg["status"] != "done":
            continue
        if (summary or relation == "child") and msg["kind"] != "ask":
            continue
        row = dict(relation=relation, node=node["id"], parent="" if boundary else node["parent"],
                   anchor="" if boundary else node["anchor"], message=msg["id"],
                   kind=msg["kind"], question=msg["question"])
        if relation != "child":
            row["answer"] = msg["answer"]
        if cutoff and msg["id"] == cutoff["anchor"]:
            if cutoff["quote"]:
                row["quote"] = cutoff["quote"]
            yield row
            return
        yield row
    if cutoff:
        # Never substitute a later answer if the original fork point is unavailable.
        raise ValueError("分支的来源回答不可用")


def build_context(nodes, node_id, summary=False) -> list[dict]:
    """Produce one row per completed exchange, grouped by conversation.

    node/message identify the exchange. parent/anchor point to the source answer.
    For ordinary questions, quote marks the selected text at each ancestor cutoff.
    Direct child rows are navigation hints with questions only. Summaries re-root
    the subtree and use its original exchanges, never quotes or previous summaries.
    """
    rows = []
    if summary:
        for node in _subtree(nodes, node_id):
            relation = "current" if node["id"] == node_id else "descendant"
            rows.extend(_records(node, relation, summary=True))
        return rows

    path = _lineage(nodes, node_id)
    for parent, child in zip(path, path[1:]):
        rows.extend(_records(parent, "ancestor", cutoff=child))
    rows.extend(_records(nodes[node_id], "current"))
    for child in nodes.values():
        if child["parent"] == node_id:
            rows.extend(_records(child, "child"))
    return rows
