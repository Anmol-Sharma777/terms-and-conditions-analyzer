document.addEventListener("DOMContentLoaded", () => {
  const fileInput = document.getElementById("terms_file");
  const dropZone = document.getElementById("drop-zone");
  const selectedFile = document.getElementById("file-selected");
  const textArea = document.getElementById("terms_text");
  const charCount = document.getElementById("char-count");
  const clearButton = document.getElementById("clear-text");
  const aiToggle = document.getElementById("use_ai");
  const aiSettings = document.getElementById("ai-settings");
  const form = document.getElementById("analyze-form");
  const submitButton = document.getElementById("analyze-button");

  const updateCount = () => {
    if (charCount && textArea) charCount.textContent = `${textArea.value.length.toLocaleString()} characters`;
  };
  updateCount();
  textArea?.addEventListener("input", updateCount);

  clearButton?.addEventListener("click", () => {
    if (textArea) {
      textArea.value = "";
      updateCount();
      textArea.focus();
    }
  });

  const showFile = (file) => {
    if (!file || !selectedFile) return;
    selectedFile.textContent = `Selected: ${file.name}`;
  };
  fileInput?.addEventListener("change", () => showFile(fileInput.files[0]));

  ["dragenter", "dragover"].forEach((eventName) => {
    dropZone?.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropZone.classList.add("dragover");
    });
  });
  ["dragleave", "drop"].forEach((eventName) => {
    dropZone?.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropZone.classList.remove("dragover");
    });
  });
  dropZone?.addEventListener("drop", (event) => {
    const files = event.dataTransfer?.files;
    if (!files?.length || !fileInput) return;
    try {
      const transfer = new DataTransfer();
      transfer.items.add(files[0]);
      fileInput.files = transfer.files;
      showFile(files[0]);
    } catch (_) {
      selectedFile.textContent = "Please use the browse button to select your file.";
    }
  });

  const updateAISettings = () => aiSettings?.classList.toggle("visible", Boolean(aiToggle?.checked));
  updateAISettings();
  aiToggle?.addEventListener("change", updateAISettings);

  form?.addEventListener("submit", (event) => {
    const hasFile = Boolean(fileInput?.files?.length);
    const hasText = Boolean(textArea?.value.trim());
    if (!hasFile && (!hasText || textArea.value.trim().length < 200)) {
      event.preventDefault();
      textArea?.focus();
      if (textArea) textArea.setCustomValidity("Please enter at least 200 characters or upload a document.");
      textArea?.reportValidity();
      return;
    }
    textArea?.setCustomValidity("");
    if (submitButton) {
      submitButton.disabled = true;
      const label = submitButton.querySelector(".button-label");
      if (label) label.textContent = "Analyzing document…";
      submitButton.querySelector(".button-icon")?.classList.add("button-loading");
    }
  });
});
