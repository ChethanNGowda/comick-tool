import fs from "node:fs";
import path from "node:path";

const TEMP_IMAGE = /\.(?:png|jpe?g|webp|gif|avif)(?:\.invalid-[0-9a-f-]+)?$/i;
const PARTIAL_IMAGE = /^\..+\.(?:png|jpe?g|webp|gif|avif)\.[0-9a-f-]+\.part$/i;

/** Delete image files and interrupted image writes under one tool-owned folder. */
export function clearTemporaryImageFolder(folder) {
  const root = path.resolve(folder);
  let rootStat;
  try { rootStat = fs.lstatSync(root); }
  catch (error) { if (error?.code === "ENOENT") return []; throw error; }
  if (rootStat.isSymbolicLink() || !rootStat.isDirectory()) {
    throw new Error("Temporary image folder must be a real directory");
  }

  const removed = [];
  const visit = (directory) => {
    for (const name of fs.readdirSync(directory)) {
      const child = path.join(directory, name);
      const stat = fs.lstatSync(child);
      if (stat.isSymbolicLink()) continue;
      if (stat.isDirectory()) {
        visit(child);
        if (fs.readdirSync(child).length === 0) fs.rmdirSync(child);
      } else if (stat.isFile() && (TEMP_IMAGE.test(name) || PARTIAL_IMAGE.test(name))) {
        fs.rmSync(child);
        removed.push(child);
      }
    }
  };
  visit(root);
  return removed;
}
