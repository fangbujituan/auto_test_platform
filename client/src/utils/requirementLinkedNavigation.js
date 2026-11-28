export function findLinkedTreeNode(nodes, type, id) {
  for (const node of nodes || []) {
    if (node.type === type && Number(node.raw_id) === Number(id)) return node
    const child = findLinkedTreeNode(node.children, type, id)
    if (child) return child
  }
  return null
}
