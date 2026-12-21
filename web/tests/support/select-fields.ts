// Form unit tests exercise field bindings without a browser layout or a portalled menu.
// Browser specs exercise the actual Select trigger, focus and options.
import { config } from '@vue/test-utils'
import { beforeEach, afterEach } from 'vitest'
import { NativeSelect, NativeSelectOption } from '@/components/ui/native-select'
const original = config.global.stubs
beforeEach(() => {
  config.global.stubs = { ...original, Select: NativeSelect, SelectItem: NativeSelectOption }
})
afterEach(() => {
  config.global.stubs = original
})
