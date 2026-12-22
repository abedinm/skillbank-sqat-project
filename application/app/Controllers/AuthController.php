<?php
class AuthController extends Controller
{
    public function registerForm()
    {
        $this->view('auth/register');
    }

    public function register()
    {
        $errors = [];
        $name     = post_string('name');
        $email    = post_string('email');
        $password = post_string('password', false);

        // Limits match the column sizes in schema.sql (name 100, email 150); a longer
        // value would otherwise reach MySQL and end in an uncaught exception.
        if ($name === '') {
            $errors[] = 'Name is required.';
        } elseif (mb_strlen($name) > 100) {
            $errors[] = 'Name must be at most 100 characters.';
        }
        if ($email === '') {
            $errors[] = 'Email is required.';
        } elseif (mb_strlen($email) > 150 || !filter_var($email, FILTER_VALIDATE_EMAIL)) {
            $errors[] = 'Enter a valid email address.';
        }
        if (strlen($password) < 6) {
            $errors[] = 'Password must be at least 6 characters.';
        } elseif (strlen($password) > 72) {
            // bcrypt only uses the first 72 bytes, so a longer password would be
            // silently truncated.
            $errors[] = 'Password must be at most 72 characters.';
        }
        if (!$errors && User::emailExists($email)) $errors[] = 'That email is already registered.';

        if ($errors) {
            $this->view('auth/register', ['errors' => $errors]);
            return;
        }
        $id = User::create($name, $email, password_hash($password, PASSWORD_DEFAULT));
        start_authenticated_session($id);
        set_flash('Welcome to SkillBank! You start with 3 credits.');
        redirect('dashboard');
    }

    public function loginForm()
    {
        $this->view('auth/login');
    }

    public function login()
    {
        $user = User::findByEmail(post_string('email'));
        if ($user && password_verify(post_string('password', false), $user['password_hash'])) {
            start_authenticated_session($user['id']);
            set_flash('Logged in.');
            redirect('dashboard');
        }
        $this->view('auth/login', ['error' => 'Wrong email or password.']);
    }

    public function logout()
    {
        session_destroy();
        redirect('');
    }
}
