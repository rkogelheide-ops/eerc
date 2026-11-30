// Progressive enhancement for the catalogue site. Every page works without
// this script: the citation stays selectable text and the copy button stays hidden.

function setUpCopyButtons() {
  for (const button of document.querySelectorAll("[data-copy-target]")) {
    const target = document.getElementById(button.dataset.copyTarget);
    const status = document.getElementById("copy-status");
    if (!target || !navigator.clipboard) continue;
    button.hidden = false;
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(target.textContent.trim());
        if (status) status.textContent = button.dataset.copied || "Copied";
      } catch {
        // Clipboard refused: the citation remains selectable text.
      }
    });
  }
}

setUpCopyButtons();
