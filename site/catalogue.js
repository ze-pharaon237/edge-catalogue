// Affiche le catalogue à partir des données que build.py écrit dans index.html
// ({ siteUrl, extensions: [{ id, name, description, icon, repo: { name, url }, versions: [...] }] }).
const data = JSON.parse(document.getElementById("catalogue").textContent);

function fill(root, values) {
  for (const el of root.querySelectorAll("[data-field]")) {
    const value = values[el.dataset.field];
    if (value === undefined) continue;
    if (typeof value === "function") value(el);
    else el.textContent = value;
  }
}

function link(text, href) {
  return (el) => {
    if (text !== undefined) el.textContent = text;
    el.href = href;
  };
}

function card(ext) {
  const node = document.getElementById("card").content.cloneNode(true);
  const [latest, ...older] = ext.versions;
  const icon = node.querySelector(".icon");
  if (ext.icon) icon.src = ext.icon;
  else icon.replaceWith(Object.assign(document.createElement("div"), { className: "icon placeholder" }));
  fill(node, {
    name: ext.name,
    repo: link(ext.repo.name, ext.repo.url),
    id: ext.id,
    description: ext.description,
    install: link(`Installer v${latest.version}`, latest.url),
    date: latest.date,
    notes: link(undefined, latest.notes),
    older: (details) => {
      if (!older.length) return details.remove();
      details.querySelector("summary").textContent = `Versions précédentes (${older.length})`;
      const list = details.querySelector("ul");
      for (const v of older) {
        const row = document.getElementById("older-version").content.cloneNode(true);
        fill(row, { version: link(`v${v.version}`, v.url), date: v.date, notes: link(undefined, v.notes) });
        list.append(row);
      }
    },
  });
  return node;
}

// Stratégie ExtensionSettings : le site comme source d'installation, chaque extension autorisée.
function policy() {
  const settings = { "*": { install_sources: [`${data.siteUrl}/*`] } };
  for (const ext of data.extensions) settings[ext.id] = { installation_mode: "allowed" };
  return [
    '$k = "HKLM:\\SOFTWARE\\Policies\\Microsoft\\Edge"',
    "if (!(Test-Path $k)) { New-Item -Path $k -Force | Out-Null }",
    `New-ItemProperty -Path $k -Name ExtensionSettings -PropertyType String -Value '${JSON.stringify(settings)}' -Force | Out-Null`,
  ].join("\n");
}

if (data.extensions.length) document.getElementById("extensions").replaceChildren(...data.extensions.map(card));
document.getElementById("policy").textContent = policy();
document.getElementById("update-url").textContent = `"update_url": "${data.siteUrl}/update.xml"`;

for (const btn of document.querySelectorAll("[data-copy]")) {
  btn.onclick = async () => {
    await navigator.clipboard.writeText(btn.nextElementSibling.textContent);
    btn.textContent = "Copié";
    setTimeout(() => (btn.textContent = "Copier"), 1500);
  };
}
