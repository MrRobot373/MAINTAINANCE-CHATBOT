// The excavator on the landing page: each area shows one of its known faults.
const zones = document.querySelectorAll("[data-zone]");
for (const zone of zones) {
  zone.style.left = `${zone.dataset.x}%`;
  zone.style.top = `${zone.dataset.y}%`;
  zone.addEventListener("click", () => {
    for (const other of zones) other.setAttribute("aria-pressed", String(other === zone));
    for (const fault of document.querySelectorAll("[data-fault]")) {
      fault.hidden = fault.dataset.fault !== zone.dataset.zone;
    }
  });
}
document.querySelector(".rig").classList.add("ready");
