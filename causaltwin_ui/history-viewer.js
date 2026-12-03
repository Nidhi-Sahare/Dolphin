import {focusStudyBay, updateBay} from "/bridge-scene.js";

const stageSelector = document.querySelector(".history-stages");
const buttons = [...stageSelector.querySelectorAll("[data-history-stage]")];

function selectStage(button) {
  const template = document.getElementById(button.dataset.historyStage);
  updateBay([...template.content.cloneNode(true).childNodes], template.dataset.asset);
  focusStudyBay();
  for (const item of buttons) item.setAttribute("aria-pressed", String(item === button));
  document.querySelector("[data-selected-stage]").textContent = button.textContent.trim();
}

stageSelector.addEventListener("click", (event) => {
  const button = event.target.closest("[data-history-stage]");
  if (button) selectStage(button);
});
stageSelector.hidden = false;
document.querySelector(".history-viewer").hidden = false;
selectStage(buttons[0]);
