import { needsReview, type Analysis } from './types'

function csvCell(value: unknown): string {
  const text = value === null || value === undefined ? '' : String(value)
  // Neutralize spreadsheet formulas in user-controlled labels and notes.
  const safe = /^\s*[=+\-@]|^[\t\r\n]/.test(text) ? "'" + text : text
  return '"' + safe.replaceAll('"', '""') + '"'
}

export function toCSV(data: Analysis): string {
  const rows: unknown[][] = [[
    'point_id', 'chart', 'series', 'ear', 'conduction', 'masking', 'frequency_hz', 'raw_frequency_hz',
    'intensity_db_hl', 'raw_intensity_db_hl', 'response', 'source_x', 'source_y',
    'point_reviewed', 'calibration_confirmed', 'needs_review', 'issues', 'note',
  ]]
  for (const point of data.points) {
    const series = data.series.find(s => s.id === point.series_id)
    const chart = data.charts.find(c => c.id === series?.chart_id)
    rows.push([
      point.id, chart?.label, series?.label, series?.ear, series?.conduction, series?.masking,
      point.frequency_hz, point.raw_frequency_hz, point.intensity_db, point.raw_intensity_db, point.response,
      point.source.x, point.source.y, point.reviewed, chart?.calibration_confirmed,
      needsReview(point, series, chart), point.issues.join('; '), point.note,
    ])
  }
  return '\uFEFF' + rows.map(row => row.map(value =>
    typeof value === 'number' ? String(value) : csvCell(value)).join(',')).join('\r\n')
}

export function download(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url; link.download = filename; link.click()
  setTimeout(() => URL.revokeObjectURL(url), 15000)
}

export function exportJSON(data: Analysis, original: Analysis | null) {
  // Deliberately omit image bytes from exports; source coordinates and original values remain.
  const { image_data_url: _image, ...current } = data
  const initial = original ? (() => {
    const { image_data_url: _originalImage, ...rest } = original
    return rest
  })() : null
  download(new Blob([JSON.stringify({
    format_version: 1, application: 'Audiogram Studio', clinical_use: false,
    current, original_recognition: initial,
  }, null, 2)], { type: 'application/json' }), 'audiogram.json')
}

export function serializedSVG(svg: SVGSVGElement): string {
  const clone = svg.cloneNode(true) as SVGSVGElement
  const properties = ['fill', 'stroke', 'color', 'font-family', 'font-size', 'font-weight', 'stroke-dasharray', 'opacity']
  const source = [svg, ...svg.querySelectorAll('*')]
  const targets = [clone, ...clone.querySelectorAll('*')]
  source.forEach((element, index) => {
    const computed = getComputedStyle(element)
    for (const property of properties) {
      targets[index].setAttribute(property, computed.getPropertyValue(property))
    }
    targets[index].removeAttribute('tabindex')
  })
  clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg')
  clone.setAttribute('width', String(svg.viewBox.baseVal.width))
  clone.setAttribute('height', String(svg.viewBox.baseVal.height))
  return new XMLSerializer().serializeToString(clone)
}

export async function exportChart(svg: SVGSVGElement, format: 'svg' | 'png') {
  const blob = new Blob([serializedSVG(svg)], { type: 'image/svg+xml;charset=utf-8' })
  if (format === 'svg') { download(blob, 'audiogram.svg'); return }
  const url = URL.createObjectURL(blob)
  try {
    const image = new Image()
    image.src = url
    await image.decode()
    const canvas = document.createElement('canvas')
    canvas.width = svg.viewBox.baseVal.width * 2
    canvas.height = svg.viewBox.baseVal.height * 2
    const context = canvas.getContext('2d')
    if (!context) throw new Error('PNG export is unavailable in this browser.')
    context.drawImage(image, 0, 0, canvas.width, canvas.height)
    const png = await new Promise<Blob>((resolve, reject) =>
      canvas.toBlob(value => value ? resolve(value) : reject(new Error('PNG export failed.')), 'image/png'))
    download(png, 'audiogram.png')
  } finally {
    URL.revokeObjectURL(url)
  }
}
