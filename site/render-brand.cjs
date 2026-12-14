// Render the two fixed-size artboards using the web project's installed Playwright.
const { resolve } = require('node:path')
const { pathToFileURL } = require('node:url')
const { chromium } = require(require.resolve('@playwright/test', { paths: [resolve(__dirname, '../web')] }))

async function render() {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage({ viewport: { width: 1600, height: 1150 } })
    await page.goto(pathToFileURL(resolve(__dirname, 'brand.html')).href)
    await page.evaluate(async () => {
      await Promise.all([...document.images].map(image => image.decode()))
      await document.fonts.ready
      if ([...document.fonts].some(font => font.status === 'error')) throw Error('Missing brand font')
    })
    await page.locator('#banner').screenshot({ path: resolve(__dirname, '../docs/assets/code-factory.png') })
    await page.locator('#preview').screenshot({ path: resolve(__dirname, 'web/static/preview.png') })
  } finally {
    await browser.close()
  }
}

render().catch(error => {
  console.error(error)
  process.exitCode = 1
})
