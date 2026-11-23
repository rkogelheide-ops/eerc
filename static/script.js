// script.js - page behavior (runs in the browser)
//
// What this file does:
//   index.html only describes WHAT is on the page, style.css HOW it looks.
//   This JavaScript file makes the page DO things: react to clicks and keys,
//   talk to the server (app.py) and redraw the list.
//
// Comments in JavaScript start with "//" (one line) or sit between
// "/*" and "*/" (several lines).
//
// Talks to the backend API via fetch(). fetch() sends an HTTP request to the
// server - the same requests that are listed in the README under "API".
//
// The script is loaded at the end of index.html, so all HTML elements
// already exist when this code runs.
//
// Tip: in the browser press F12 to open the developer tools. The "Console"
// tab shows JavaScript errors, the "Network" tab shows every request to the
// server and its response.


// --- References to HTML elements --------------------------------------------
// document.getElementById("...") finds the element with that id="..." in
// index.html. We store them in variables so we do not have to search again.
//
// "const" declares a variable that is never reassigned. (The element itself
// can still change, e.g. its text.) For values that change, use "let".

const input = document.getElementById("item-input");      // the text field
const addButton = document.getElementById("add-button");  // the "Add" button
const list = document.getElementById("item-list");        // the <ul> list
const message = document.getElementById("message");       // the status line


// Render the list. Each item looks like { id: 1, name: "Pizza" }.
//
// "Render" means: turn data into visible HTML. The simplest approach is
// used here: throw away the old list completely and build it again.
function renderList(items) {
    // Remove all old <li> entries.
    list.innerHTML = "";

    // "for ... of" goes through the array one element at a time.
    for (const item of items) {
        // Create a new list entry <li> (not visible yet, only in memory).
        const li = document.createElement("li");

        // A <span> holding the item text.
        const text = document.createElement("span");
        text.textContent = item.name;  // textContent, not innerHTML: prevents HTML injection
        // Why that matters: if someone adds an item called
        // "<img src=x onerror=alert(1)>", innerHTML would turn it into real
        // HTML and run the code. textContent always shows it as plain text.

        // The delete button for this item.
        const deleteButton = document.createElement("button");
        deleteButton.textContent = "🗑️";
        deleteButton.className = "delete";              // CSS class, see style.css
        deleteButton.title = "Delete " + item.name;     // tooltip on mouse hover

        // What happens on click: delete exactly this item.
        // The function "remembers" item.id from this loop pass (a "closure"),
        // so every button deletes its own item.
        deleteButton.addEventListener("click", function () {
            deleteItem(item.id);
        });

        // Put the pieces together: <li><span>Pizza</span><button>🗑️</button></li>
        li.appendChild(text);
        li.appendChild(deleteButton);

        // Only now does the entry appear on the page.
        list.appendChild(li);
    }
}


// --- Talking to the server --------------------------------------------------
// Requests over the network take time. "async" marks a function that can
// wait, and "await" waits for a result WITHOUT freezing the page.
// Without await, the next line would run before the answer has arrived.


// Load all items from the server.
// Sends: GET /api/items   (fetch uses GET when nothing else is given)
async function loadItems() {
    const response = await fetch("/api/items");
    // The body of the answer is JSON text; .json() turns it into a
    // JavaScript array of objects. Reading the body also takes time -> await.
    const items = await response.json();
    renderList(items);
}


// Send a new item to the server.
// Sends: POST /api/items  with the body {"name": "<text from the field>"}
async function addItem() {
    const response = await fetch("/api/items", {
        method: "POST",
        // Tells the server that the body is JSON. Flask's get_json() in
        // app.py relies on this header.
        headers: { "Content-Type": "application/json" },
        // JSON.stringify turns a JavaScript object into JSON text,
        // e.g. { name: "Pizza" } -> '{"name":"Pizza"}'
        body: JSON.stringify({ name: input.value }),
    });

    // On success the server answers with the updated list,
    // on error with { error: "..." } (see create_item in app.py).
    const data = await response.json();

    // response.ok is true for status codes 200-299 (here: 201 = created),
    // false for errors such as 400 (empty name).
    if (response.ok) {
        renderList(data);
        message.textContent = "Saved!";
        input.value = "";   // clear the text field for the next entry
    } else {
        message.textContent = "Error: " + data.error;
    }
}


// Delete an item by id, e.g. DELETE /api/items/3
async function deleteItem(id) {
    // The id is put into the URL: "/api/items/" + 3 -> "/api/items/3"
    const response = await fetch("/api/items/" + id, { method: "DELETE" });
    const items = await response.json();   // the server returns the new list
    renderList(items);
    message.textContent = "Deleted!";
}


// --- Event listeners --------------------------------------------------------
// addEventListener("event", function) means: "when this event happens,
// call this function". The function is passed WITHOUT brackets: addItem,
// not addItem() - otherwise it would be called right now, once.

// Click on "Add".
addButton.addEventListener("click", addItem);

// Pressing Enter in the text field does the same as clicking "Add".
// "keydown" fires for every key; event.key tells us which one it was.
input.addEventListener("keydown", function (event) {
    if (event.key === "Enter") {   // === compares value AND type (strict)
        addItem();
    }
});


// --- Start ------------------------------------------------------------------
// Fill the list once when the page opens.
loadItems();
