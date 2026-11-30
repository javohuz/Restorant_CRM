// Navigation for the static design preview only.
(() => {
  const groups = [
    {
      title: "Start",
      pages: [["Preview home", "index.html"]],
    },
    {
      title: "Employee view",
      pages: [
        ["Employee sign in", "employee-login.html"],
        ["Clock in / out", "employee.html"],
        ["Confirmation", "employee-success.html"],
        ["My profile", "my-profile.html"],
      ],
    },
    {
      title: "Admin access",
      pages: [
        ["Admin sign in", "admin-login.html"],
      ],
    },
    {
      title: "Admin workspace",
      pages: [
        ["Dashboard", "dashboard.html"],
        ["Employees", "employees.html"],
        ["Add / edit employee", "employee-form.html"],
        ["Attendance", "attendance.html"],
        ["Correct record", "correction.html"],
        ["CSV export", "export.html"],
        ["Device access", "device-access.html"],
      ],
    },
    {
      title: "Employee profiles",
      pages: [
        ["staff 1", "staff-1-profile.html"],
        ["staff 2", "staff-2-profile.html"],
        ["Farida Karimova", "farida-profile.html"],
        ["Aziz Rahmonov", "aziz-profile.html"],
        ["Malika Saidova", "malika-profile.html"],
      ],
    },
  ];

  const page = decodeURIComponent(location.pathname.split("/").pop() || "index.html");
  const allPages = groups.flatMap((group) => group.pages);
  const current = allPages.find(([, file]) => file === page);

  const bar = document.createElement("div");
  bar.className = "dev-bar";
  bar.innerHTML = `
    <button class="dev-bar-toggle" type="button" aria-controls="dev-drawer" aria-expanded="false">
      <span class="dev-menu-icon" aria-hidden="true">☰</span><span>DEV MODE</span>
    </button>
    <span class="dev-bar-current"></span>
    <span class="dev-bar-caption">Frontend preview · ${allPages.length} pages</span>
  `;
  bar.querySelector(".dev-bar-current").textContent = current ? current[0] : "Design preview";

  const drawer = document.createElement("aside");
  drawer.id = "dev-drawer";
  drawer.className = "dev-drawer";
  drawer.setAttribute("aria-label", "Design preview pages");
  drawer.setAttribute("aria-hidden", "true");
  drawer.inert = true;
  drawer.innerHTML = `
    <div class="dev-drawer-head">
      <div><span class="dev-drawer-kicker">JINGISKAN</span><h2>Dev mode</h2><p>Jump to any design screen.</p></div>
      <button class="dev-drawer-close" type="button" aria-label="Close Dev mode">×</button>
    </div>
    <nav class="dev-drawer-nav" aria-label="All preview pages"></nav>
    <div class="dev-drawer-footer">Static preview · No data is saved</div>
  `;

  const nav = drawer.querySelector(".dev-drawer-nav");
  for (const group of groups) {
    const section = document.createElement("section");
    section.className = "dev-nav-group";
    const heading = document.createElement("h3");
    heading.textContent = group.title;
    section.append(heading);
    for (const [label, file] of group.pages) {
      const link = document.createElement("a");
      link.href = file;
      link.textContent = label;
      if (file === page) {
        link.classList.add("is-current");
        link.setAttribute("aria-current", "page");
      }
      section.append(link);
    }
    nav.append(section);
  }

  const backdrop = document.createElement("div");
  backdrop.className = "dev-backdrop";
  backdrop.hidden = true;
  document.body.classList.add("dev-preview");
  document.body.prepend(bar, drawer, backdrop);

  const toggle = bar.querySelector(".dev-bar-toggle");
  const close = drawer.querySelector(".dev-drawer-close");
  const pageContent = [...document.body.children].filter(
    (element) => element !== bar && element !== drawer && element !== backdrop,
  );

  function setOpen(open) {
    document.body.classList.toggle("dev-nav-open", open);
    toggle.setAttribute("aria-expanded", String(open));
    drawer.setAttribute("aria-hidden", String(!open));
    drawer.inert = !open;
    backdrop.hidden = !open;
    bar.inert = open;
    for (const element of pageContent) element.inert = open;
    (open ? close : toggle).focus();
  }

  toggle.addEventListener("click", () => setOpen(true));
  close.addEventListener("click", () => setOpen(false));
  backdrop.addEventListener("click", () => setOpen(false));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && document.body.classList.contains("dev-nav-open")) {
      setOpen(false);
    }
  });
})();
