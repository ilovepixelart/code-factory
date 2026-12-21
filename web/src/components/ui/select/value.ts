// Reka reserves '' for an unset selection. Keep explicit reset choices selectable.
export function keyFor(value: string | number) {
  return typeof value === 'string' ? ':' + value : value
}
