import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// Pretendard (SIL OFL 1.1), from the npm package; licence copy in public/licenses/.
import 'pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css'
import './fonts.css'
import './index.css'
import App from './App.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
