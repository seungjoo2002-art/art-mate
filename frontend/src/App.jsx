import { RouterProvider } from 'react-router-dom'
import AuthProvider from './app/providers/AuthProvider'
import ConfirmProvider from './app/providers/ConfirmProvider'
import { router } from './app/router'

export default function App() {
  return (
    <AuthProvider>
      <ConfirmProvider>
        <RouterProvider router={router} />
      </ConfirmProvider>
    </AuthProvider>
  )
}
