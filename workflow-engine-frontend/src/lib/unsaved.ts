// Whether an editor holds unsaved changes, so app-wide actions such as signing out can warn first.
let unsaved = false;

export function setUnsavedChanges(value: boolean): void {
  unsaved = value;
}

export function hasUnsavedChanges(): boolean {
  return unsaved;
}
