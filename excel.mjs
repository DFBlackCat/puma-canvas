import { mkdir, readFile, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [modules, input, output, preview] = process.argv.slice(2);
const require = createRequire(resolve(modules, "..", "puma-workbench.cjs"));
const entry = require.resolve("@oai/artifact-tool");
const { Workbook, SpreadsheetFile } = await import(pathToFileURL(entry));
const workbook = Workbook.create();
const sheets = JSON.parse(await readFile(input, "utf8"));

const sanitizeFormula = (value) => {
  const text = typeof value === "string" ? value : String(value);
  if (/^[\s\u0009\u000a\u000d]*[']?[\s\u0009\u000a\u000d]*(?:=|\uff1d)/.test(text)) {
    return (text.startsWith("'") ? "'" : "''") + text;
  }
  return /^[\s\u0009\u000a\u000d]*(?:[+\-@]|[\uff0b\uff0d\uff20])/.test(text) ? "'" + text : text;
};

if (preview) await mkdir(preview, { recursive: true });
for (const { name, title: specTitle, subtitle, columns, widths, rows, wrap, rowHeight, colorColumn, dateCells, numberColumns = [] } of sheets) {
  const sheet = workbook.worksheets.add(name);
  const end = String.fromCharCode(64 + columns.length);
  const title = sheet.getRange("A1:" + end + "1");
  title.merge();
  title.values = [[sanitizeFormula(specTitle ?? ("PUMA  /  " + name.toUpperCase()))]];
  title.format = { fill: "#162853", font: { name: "Aptos", size: 17, bold: true, color: "#FFFFFF" }, rowHeight: 32 };
  const caption = sheet.getRange("A2:" + end + "2");
  caption.merge();
  caption.values = [[sanitizeFormula(subtitle)]];
  caption.format = { fill: "#E7F0F2", font: { name: "Aptos", size: 11, color: "#164357" }, rowHeight: 23 };
  const header = sheet.getRangeByIndexes(3, 0, 1, columns.length);
  header.values = [columns.map(sanitizeFormula)];
  header.format = { fill: "#244688", font: { name: "Aptos", bold: true, color: "#FFFFFF" }, rowHeight: 23 };
  widths.forEach((width, index) => {
    sheet.getRangeByIndexes(0, index, rows.length + 4, 1).format.columnWidthPx = width;
  });
  if (rows.length) {
    const body = sheet.getRangeByIndexes(4, 0, rows.length, columns.length);
    const numberIndexes = new Set(numberColumns.map((column) => columns.indexOf(column)));
    const flags = dateCells || rows.map(() => columns.map(() => false));
    // Rows arrive already typed by the Python projection. Reassert literal
    // strings for user-facing text so numeric-looking identifiers stay text.
    body.format.font = { name: "Aptos", size: 11, color: "#152131" };
    columns.forEach((column, index) => {
      if (numberIndexes.has(index)) return;
      rows.forEach((row, rowIndex) => {
        const cell = sheet.getRangeByIndexes(4 + rowIndex, index, 1, 1);
        if (flags[rowIndex] && flags[rowIndex][index]) {
          cell.setNumberFormat("yyyy-mm-dd hh:mm:ss.000");
          cell.format.horizontalAlignment = "left";
        } else {
          cell.setNumberFormat("@");
        }
      });
    });
    body.values = rows.map((row, rowIndex) => row.map((value, index) => {
      if (value === null || value === undefined) return null;
      if (flags[rowIndex] && flags[rowIndex][index]) return value;
      if (numberIndexes.has(index)) return value;
      return sanitizeFormula(value);
    }));
    const safeTableName = ("T_" + String(name || "Sheet").replace(/[^A-Za-z0-9_]/g, "_") + "Table").slice(0, 60);
    const table = sheet.tables.add("A4:" + end + (rows.length + 4), true, safeTableName);
    table.style = "TableStyleMedium2";
    table.showBandedRows = true;
    if (wrap) {
      body.format.wrapText = true;
      body.format.rowHeight = rowHeight;
      body.format.verticalAlignment = "center";
    }
    const colorIndex = columns.indexOf(colorColumn);
    if (colorIndex >= 0) {
      const colors = {
        "Passed": ["#DAF2E5", "#0A4C37"], "All checks passed": ["#DAF2E5", "#0A4C37"],
        "Failed": ["#FAE4E4", "#8F2833"], "Failed checks": ["#FAE4E4", "#8F2833"],
        "Needs review": ["#FFF1D1", "#70450C"],
      };
      rows.forEach((row, index) => {
        const tone = colors[row[colorIndex]];
        if (tone) {
          const cell = sheet.getRangeByIndexes(4 + index, colorIndex, 1, 1);
          cell.format.fill = tone[0];
          cell.format.font = { name: "Aptos", size: 11, bold: true, color: tone[1] };
        }
      });
    }
  }
  sheet.showGridLines = false;
  sheet.freezePanes.freezeRows(4);
  if (preview) {
    const image = await workbook.render({ sheetName: name, range: "A1:" + end + Math.min(rows.length + 4, 9), scale: 1 });
    await writeFile(join(preview, name + ".png"), new Uint8Array(await image.arrayBuffer()));
  }
}
const file = await SpreadsheetFile.exportXlsx(workbook);
await file.save(output);

