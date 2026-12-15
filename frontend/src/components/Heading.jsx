// Page heading shared by the sign-in screens and the time machine.
export function Heading({ title, subtitle, children }) {
  return <div className="tm-heading">
    <h1>{title}</h1>
    {subtitle && <p>{subtitle}</p>}
    {children}
  </div>
}
