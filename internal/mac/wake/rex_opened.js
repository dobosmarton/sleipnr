// Runs a command each time Rex comes to the front on this Mac. `sleipnr wake watch` keeps it running.
//
//   osascript -l JavaScript -e "$(cat rex_opened.js)" BUNDLE_ID PROGRAM ARGUMENTS...
ObjC.import("AppKit");

const PAUSE_SECONDS = 60; // switching back and forth between windows is one opening

function run([wanted, program, ...options]) {
  let last = 0;
  const activated = (note) => {
    const app = note.userInfo.objectForKey("NSWorkspaceApplicationKey");
    const now = Date.now() / 1000;
    if (ObjC.unwrap(app.bundleIdentifier) !== wanted || now - last < PAUSE_SECONDS) return;
    last = now;
    $.NSTask.launchedTaskWithLaunchPathArguments(program, $(options));
  };
  ObjC.registerSubclass({
    name: "Watcher",
    methods: { "activated:": { types: ["void", ["id"]], implementation: activated } },
  });
  const watcher = $.Watcher.alloc.init;
  $.NSWorkspace.sharedWorkspace.notificationCenter.addObserverSelectorNameObject(
    watcher, "activated:", "NSWorkspaceDidActivateApplicationNotification", $());
  $.NSRunLoop.currentRunLoop.run;
}
