import { ElMessageBox } from 'element-plus'
import { useZIndex } from 'element-plus/es/hooks/use-z-index/index'

export const REQUIREMENT_Z_INDEX = 10000

export function useRequirementConfirm() {
  // Programmatic message boxes do not inherit the page's local config provider.
  // Share Element Plus's counter and base so nested dialogs cannot cover them.
  const { nextZIndex } = useZIndex(REQUIREMENT_Z_INDEX)
  return (message, title, options = {}) => ElMessageBox.confirm(message, title, {
    ...options,
    zIndex: nextZIndex(),
  })
}
