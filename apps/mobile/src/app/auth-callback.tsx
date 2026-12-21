import { Redirect } from 'expo-router';

// Google sign-in returns here. The sign-in screen finishes the session, so
// this route only needs to send the user on.
export default function AuthCallback() {
  return <Redirect href="/" />;
}
