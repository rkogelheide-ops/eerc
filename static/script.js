// script.js - page behavior (runs in the browser)
//
// Talks to the backend API via fetch().

const input = document.getElementById("item-input");
const addButton = document.getElementById("add-button");
const list = document.getElementById("item-list");
const message = document.getElementById("message");


// Render the list. Each item looks like { id: 1, name: "Pizza" }.
function renderList(items) {
    list.innerHTML = "";
    for (const item of items) {
        const li = document.createElement("li");

        const text = document.createElement("span");
        text.textContent = item.name;  // textContent, not innerHTML: prevents HTML injection

        const deleteButton = document.createElement("button");
        deleteButton.textContent = "🗑️";
        deleteButton.className = "delete";
        deleteButton.title = "Delete " + item.name;
        deleteButton.addEventListener("click", function () {
            deleteItem(item.id);
        });

        li.appendChild(text);
        li.appendChild(deleteButton);
        list.appendChild(li);
    }
}


// Load all items from the server.
async function loadItems() {
    const response = await fetch("/api/items");
    const items = await response.json();
    renderList(items);
}


// Send a new item to the server.
async function addItem() {
    const response = await fetch("/api/items", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: input.value }),
    });

    const data = await response.json();

    if (response.ok) {
        renderList(data);
        message.textContent = "Saved!";
        input.value = "";
    } else {
        message.textContent = "Error: " + data.error;
    }
}


// Delete an item by id, e.g. DELETE /api/items/3
async function deleteItem(id) {
    const response = await fetch("/api/items/" + id, { method: "DELETE" });
    const items = await response.json();
    renderList(items);
    message.textContent = "Deleted!";
}


addButton.addEventListener("click", addItem);

input.addEventListener("keydown", function (event) {
    if (event.key === "Enter") {
        addItem();
    }
});

loadItems();
