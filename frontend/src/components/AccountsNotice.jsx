// Shown on Login/Signup/ManagerLogin. The backend has no /auth/* routes yet
// (see README's "Not yet implemented" section), so submitting these forms
// will fail — this sets that expectation up front instead of surprising the
// user with a raw network-error toast after they've filled out the form.
export default function AccountsNotice() {
  return (
    <div className="bg-amber-50 border border-amber-200 rounded-2xl p-3 mb-4 text-xs text-amber-900">
      <strong>Accounts aren't live yet.</strong> Sign-in and sign-up aren't
      connected to a backend yet, so this form won't be able to save an
      account. Listings and the chat search below work without one.
    </div>
  );
}
