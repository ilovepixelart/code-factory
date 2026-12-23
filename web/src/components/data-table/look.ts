import { ArrowDown02Icon, ArrowUp02Icon, ArrowUpDownIcon } from '@hugeicons/core-free-icons'

// The look every table shares with shadcn-vue's Data Table example, for the shared DataTable and
// for the few plain Tables that are too short to need it.

/** The shared surface for a table, including its header. */
export const FRAME = 'overflow-hidden rounded-xl bg-card md:ring-1 md:ring-border/60'

/** The shared table uses spacing between rows, including inside the generated header. */
export const TEXT = 'text-sm [&_tr[data-slot=table-row]]:border-0'

/** A header row: the cells' size, whether a column sorts or not, as in the example. */
export const HEAD = 'bg-muted text-sm'

/** A body row's height: the example's 48 px rows. */
export const ROW = 'h-12 md:focus-within:bg-muted/60'

/** An amount (a count, a cost, a share): right-aligned, figures of one width, medium weight. */
export const AMOUNT = { head: 'text-right', cell: 'text-right font-medium tabular-nums' }

/** Any other figure (a number, a duration, an age): right-aligned in figures of one width. */
export const NUMBER = { head: 'text-right', cell: 'text-right tabular-nums whitespace-nowrap' }

/** A table whose rows turn into cards when their available frame is below 58 rem (CF-1207). */
export const STACKED = {
  frame: '@container/table @max-[58rem]/table:rounded-none @max-[58rem]/table:bg-transparent',
  table:
    '@max-[58rem]/table:block @max-[58rem]/table:[&_th]:px-1 @max-[58rem]/table:[&_td]:px-1 @max-[58rem]/table:[&_[data-header-sort]]:px-1 @max-[58rem]/table:[&_[data-header-sort]]:gap-1',
  header: '@max-[58rem]/table:hidden',
  body: '@max-[58rem]/table:grid @max-[58rem]/table:gap-3',
  surface: '@max-[58rem]/table:rounded-2xl @max-[58rem]/table:bg-card @max-[58rem]/table:shadow-xs',
  // A card's cells sit on its own padding, not each on a table cell's.
  row: '@max-[58rem]/table:h-auto @max-[58rem]/table:flex @max-[58rem]/table:flex-wrap @max-[58rem]/table:items-center @max-[58rem]/table:gap-x-3 @max-[58rem]/table:gap-y-1 @max-[58rem]/table:px-4 @max-[58rem]/table:py-3 @max-[58rem]/table:*:p-0',
  labelledRow:
    '@max-[58rem]/table:h-auto @max-[58rem]/table:grid @max-[58rem]/table:grid-cols-2 @max-[58rem]/table:items-start @max-[58rem]/table:gap-x-4 @max-[58rem]/table:gap-y-3 @max-[58rem]/table:px-4 @max-[58rem]/table:py-3 @max-[58rem]/table:*:p-0',
  labelledCell:
    '@max-[58rem]/table:min-w-0 @max-[58rem]/table:whitespace-normal @max-[58rem]/table:wrap-anywhere @max-[58rem]/table:text-left @max-[58rem]/table:first:col-span-2 @max-[58rem]/table:first:font-semibold',
}

/** A sortable header's icon: the example's up-down mark, or the direction it is sorted in. */
export const SORT_ICON = {
  descending: ArrowDown02Icon,
  ascending: ArrowUp02Icon,
  none: ArrowUpDownIcon,
}
