import { Fragment } from 'react'

// Both supported locales group thousands with commas. Keep the formatted
// text intact for copying while allowing a narrow row to break between groups.
export default function GroupedAmount({ children }) {
  if (typeof children !== 'string' || !children.includes(',')) return children
  return children.split(',').map((group, index) => (
    <Fragment key={index}>{index > 0 && <>,<wbr /></>}{group}</Fragment>
  ))
}
