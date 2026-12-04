import React from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import './styles.css'

class ErrorBoundary extends React.Component<{ children: React.ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  render() {
    return this.state.failed
      ? <main className="fatal" role="alert"><h1>Audiogram Studio could not render this session.</h1>
        <p>The page encountered an unexpected error. Reload to start again. No scan has been saved to storage.</p>
        <button onClick={() => window.location.reload()}>Reload application</button></main>
      : this.props.children
  }
}
createRoot(document.getElementById('root')!).render(<React.StrictMode><ErrorBoundary><App /></ErrorBoundary></React.StrictMode>)
