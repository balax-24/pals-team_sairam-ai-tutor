"""
Draft practice questions for the twelve concepts that have none in the question bank.

These were written with AI help and nobody has reviewed them yet, so learners do not see them. To approve one,
check the prompt, every option, the answer and the explanation, then put your name in `reviewed_by`.
It is added to the question bank the next time the backend starts.
"""


def _q(topic, slug, fmt, difficulty, title, prompt, options, correct, explanation, reviewed_by=""):
    return {
        "topic_code": topic,
        "slug": f"q-{slug}",
        "format": fmt,
        "difficulty": difficulty,
        "title": title,
        "prompt": prompt,
        "options": [{"id": chr(97 + i), "text": text} for i, text in enumerate(options)],
        "correct": [correct],
        "explanation": explanation,
        "reviewed_by": reviewed_by,
    }


PRACTICE_DRAFTS = [
    _q(
        "html_semantics", "semantics-main", "mcq", "Easy", "The page's central content",
        "Which element should wrap the central content of a page, and be visible only once per page?",
        ["`<section>`", "`<main>`", "`<article>`", "`<div>`"], "b",
        "`<main>` marks the central content, and screen readers can jump straight to it. A page can have many sections, articles and divs.",
    ),
    _q(
        "html_semantics", "semantics-heading-order", "debugging", "Medium", "Debug: a confusing outline",
        "A screen reader user says this page outline is confusing. What is the problem?\n\n```html\n<h1>Shop</h1>\n<h4>Shoes</h4>\n<p>Running shoes and boots.</p>\n```",
        ["`<h1>` cannot be followed by another heading", "`<p>` must be inside `<h4>`", "The headings jump from level 1 to level 4", "`<h4>` needs an `id`"], "c",
        "Heading levels describe the structure of the page. A subsection of an `<h1>` should be an `<h2>`; use CSS if you want it smaller.",
    ),
    _q(
        "css_box_model_selectors", "box-total-width", "mcq", "Medium", "Total width of a box",
        "With the default `box-sizing`, how wide is this box from border edge to border edge?\n\n```css\n.box {\n  width: 200px;\n  padding: 20px;\n  border: 5px solid black;\n}\n```",
        ["200px", "220px", "225px", "250px"], "d",
        "By default `width` covers only the content. Add padding on both sides (40px) and border on both sides (10px): 250px. With `border-box` it would stay 200px.",
    ),
    _q(
        "css_box_model_selectors", "specificity-id-vs-classes", "mcq", "Hard", "Which rule wins?",
        "Both rules match the same link. What colour is it?\n\n```css\n#nav a { color: red; }\n.menu .link { color: blue; }\n```",
        ["Red, because an id outweighs any number of classes", "Blue, because it comes later", "Blue, because two classes outweigh one id", "The browser default, because the rules conflict"], "a",
        "Specificity is compared before order. One id beats two classes, so order only matters when specificity is equal.",
    ),
    _q(
        "css_grid_responsive", "grid-fr-units", "mcq", "Easy", "Sharing space with fr",
        "A grid container is 600px wide with no gap and `grid-template-columns: 1fr 2fr`. The content is small. How wide are the columns?",
        ["300px and 300px", "200px and 400px", "1px and 2px", "400px and 200px"], "b",
        "`fr` units share the free space. There are 3 parts of 200px each, so the columns get 200px and 400px.",
    ),
    _q(
        "css_grid_responsive", "grid-or-flex", "scenario", "Medium", "Grid or Flexbox?",
        "You are building a timetable where every cell must line up with both its row and its column. Which layout fits best?",
        ["Flexbox with `flex-wrap`, because it wraps into rows", "Floats, because cells sit side by side", "Grid, because it controls rows and columns together", "`position: absolute` for every cell"], "c",
        "Grid works in two directions at once. Wrapped flex rows are independent of each other, so columns are not guaranteed to line up.",
    ),
    _q(
        "js_control_flow_arrays", "array-filter-map", "mcq", "Easy", "filter, then map",
        "What does this give?\n\n```javascript\n[1, 2, 3, 4].filter((n) => n % 2 === 0).map((n) => n * 10);\n```",
        ["`[20, 40]`", "`[10, 20, 30, 40]`", "`[10, 30]`", "`[2, 4]`"], "a",
        "`filter` keeps the even numbers 2 and 4, then `map` multiplies each one by 10.",
    ),
    _q(
        "js_control_flow_arrays", "loop-off-by-one", "debugging", "Medium", "Debug: an extra undefined",
        "This prints `a`, `b` and then `undefined`. What is the bug?\n\n```javascript\nconst items = ['a', 'b'];\nfor (let i = 0; i <= items.length; i++) {\n  console.log(items[i]);\n}\n```",
        ["`i` should start at 1", "`items` should be declared with `let`", "`i++` should be `++i`", "`<=` should be `<`"], "d",
        "Indexes run from 0 to `length - 1`. With `<=` the loop also reads `items[2]`, which does not exist.",
    ),
    _q(
        "responsive_design", "viewport-meta", "mcq", "Easy", "A tiny page on a phone",
        "A page with media queries still shows as a shrunken desktop page on phones. What is most likely missing from the `<head>`?",
        ["`<meta charset=\"utf-8\">`", "`<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">`", "`<link rel=\"icon\" href=\"icon.png\">`", "`<title>Home</title>`"], "b",
        "Without the viewport tag, phones lay the page out at a desktop-like width and shrink it, so the narrow-screen rules do not apply.",
    ),
    _q(
        "responsive_design", "mobile-first-query", "mcq", "Medium", "Reading a mobile-first rule",
        "What happens to `.sidebar` on a screen 500px wide?\n\n```css\n.sidebar { display: none; }\n@media (min-width: 768px) {\n  .sidebar { display: block; }\n}\n```",
        ["It is shown, because the media query comes last", "It is shown only in landscape", "It is hidden, because the media query does not apply", "It is shown at half width"], "c",
        "`min-width: 768px` applies from 768px upwards. At 500px only the first rule applies.",
    ),
    _q(
        "browser_apis", "storage-type", "mcq", "Medium", "What storage gives back",
        "What does the last line print?\n\n```javascript\nlocalStorage.setItem('level', 5);\nconsole.log(typeof localStorage.getItem('level'));\n```",
        ["`number`", "`object`", "`undefined`", "`string`"], "d",
        "Local storage keeps only strings, so 5 is saved as `'5'`. Convert it with `Number(...)` when you read it.",
    ),
    _q(
        "browser_apis", "session-or-local", "scenario", "Easy", "Keep it until the tab closes",
        "You want to remember a half-filled form while the tab is open, and forget it when the tab is closed. Which fits best?",
        ["`sessionStorage`", "`localStorage`", "A cookie that lasts one year", "A global variable, even across page reloads"], "a",
        "`sessionStorage` survives reloads but is cleared when the tab closes. `localStorage` stays until it is removed.",
    ),
    _q(
        "async_js_rest_apis", "fetch-404", "mcq", "Medium", "fetch and a 404",
        "The server answers a `fetch` request with status 404. What happens to the promise that `fetch` returned?",
        ["It rejects, so `catch` runs", "It resolves, and `response.ok` is `false`", "It never settles", "It resolves with `null`"], "b",
        "`fetch` rejects on network failures, not on HTTP error statuses. Check `response.ok` yourself.",
    ),
    _q(
        "async_js_rest_apis", "missing-await", "debugging", "Medium", "Debug: json is not a function",
        "Inside an `async` function, this fails with \"fetch(...).json is not a function\". Why?\n\n```javascript\nconst data = await fetch('/api/books').json();\n```",
        ["The server did not send JSON", "`json()` only works on arrays", "`fetch` returns a promise, so the response must be awaited before calling `json()`", "`await` cannot be used with `const`"], "c",
        "`json()` belongs to the response, not to the promise. Await the response first, then await `response.json()`.",
    ),
    _q(
        "backend_http_routing", "partial-update", "mcq", "Easy", "Changing one field",
        "A client wants to change only the phone number of an existing user. Which HTTP method is meant for a partial update?",
        ["`GET`", "`DELETE`", "`HEAD`", "`PATCH`"], "d",
        "`PATCH` changes part of a resource. `PUT` is normally used to replace the whole thing.",
    ),
    _q(
        "backend_http_routing", "params-and-query", "mcq", "Medium", "Route or query?",
        "An Express route is `/products/:id`. For the request `/products/42?sort=price`, where are the two values?",
        ["`req.params.id` is `'42'` and `req.query.sort` is `'price'`", "`req.query.id` is `'42'` and `req.params.sort` is `'price'`", "Both are in `req.body`", "Both are in `req.params`"], "a",
        "Named parts of the path go into `req.params`. Everything after `?` goes into `req.query`.",
    ),
    _q(
        "databases_sql", "sql-parameters", "scenario", "Medium", "Looking up a user safely",
        "`email` comes from a login form. Which call is safe from SQL injection?",
        ["`db.query(\"SELECT * FROM users WHERE email = '\" + email + \"'\")`", "`db.query('SELECT * FROM users WHERE email = ?', [email])`", "``db.query(`SELECT * FROM users WHERE email = '${email}'`)``", "`db.query(\"SELECT * FROM users WHERE email = '\" + email.trim() + \"'\")`"], "b",
        "A placeholder sends the value separately, so it is never read as SQL. The other three build the query by joining text.",
    ),
    _q(
        "databases_sql", "sql-left-join", "mcq", "Hard", "Customers without orders",
        "You need a list of every customer with their orders, including customers who have never ordered. Which join do you use after `FROM customers`?",
        ["`INNER JOIN orders`", "`CROSS JOIN orders`", "`LEFT JOIN orders`", "`JOIN orders`"], "c",
        "`LEFT JOIN` keeps every row from the left table and fills the missing order columns with `NULL`. `JOIN` means `INNER JOIN`, which drops those customers.",
    ),
    _q(
        "web_security_basics", "csrf-token", "mcq", "Hard", "What a CSRF token is for",
        "A server puts a secret random token in its form and checks it when the form is submitted. What does this help confirm?",
        ["That the password is strong", "That the connection is encrypted", "That the input contains no scripts", "That the request came from the site's own page and not from another site"], "d",
        "Another site can make the browser send a request with the user's cookies, but it cannot read the token. Encryption and script filtering are separate protections.",
    ),
    _q(
        "web_security_basics", "secret-key-place", "scenario", "Easy", "Where the secret key belongs",
        "Your app calls a paid service with a secret API key. Where should the key be kept?",
        ["In an environment variable on the server", "In a JavaScript file sent to the browser, with a hard-to-guess name", "In an HTML comment", "In `localStorage`"], "a",
        "Anything sent to the browser can be read by its user. Keep the key on the server and let the browser call your server.",
    ),
    _q(
        "testing_debugging", "test-that-finds-the-bug", "mcq", "Medium", "Which test finds the bug?",
        "This function should add two numbers. Which check would reveal the bug?\n\n```javascript\nfunction add(a, b) { return a - b; }\n```",
        ["`add(0, 0)` should be 0", "`add(2, 3)` should be 5", "`add(5, 0)` should be 5", "`add(1, 0)` should be 1"], "b",
        "Adding and subtracting zero give the same result, so three of the checks pass by luck. `add(2, 3)` returns -1.",
    ),
    _q(
        "testing_debugging", "read-type-error", "debugging", "Medium", "Reading an error message",
        "`user.profile.name` fails with \"Cannot read properties of undefined (reading 'name')\". Which value is undefined?",
        ["`user`", "`name`", "`user.profile`", "The whole script"], "c",
        "The message names the property being read. Reading `name` failed, so the thing just before it, `user.profile`, is undefined. If `user` were undefined it would say reading 'profile'.",
    ),
    _q(
        "pwa_fundamentals", "manifest-file", "mcq", "Easy", "Making an app installable",
        "Which file tells the browser an app's name, icons and start page, so it can be installed?",
        ["`robots.txt`", "`package.json`", "The service worker script", "The web app manifest"], "d",
        "The manifest describes how the installed app looks and where it opens. The service worker handles things like offline use.",
    ),
    _q(
        "pwa_fundamentals", "service-worker-https", "scenario", "Medium", "It works on my machine",
        "A service worker registers on `localhost`, but not on the live site at `http://shop.example`. What is the most likely reason?",
        ["Service workers need HTTPS, and `localhost` is an exception for development", "Service workers only run on phones", "The site has no database", "Service workers must be written in TypeScript"], "a",
        "A service worker can intercept requests, so browsers allow it only on secure origins. `localhost` is treated as secure for testing.",
    ),
]


def approved_drafts() -> list:
    return [q for q in PRACTICE_DRAFTS if q["reviewed_by"].strip()]
