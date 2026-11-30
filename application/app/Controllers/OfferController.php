<?php
class OfferController extends Controller
{
    // GET /  -> browse all active offers
    public function index()
    {
        $this->view('offers/index', ['offers' => Offer::active()]);
    }

    // GET /search?q=...  -> AJAX endpoint: returns just the cards (no layout)
    public function search()
    {
        $offers = Offer::search($_GET['q'] ?? '');
        if (!$offers) {
            echo '<p>No matching skills found.</p>';
            return;
        }
        foreach ($offers as $offer) {
            $this->partial('offers/_card', ['offer' => $offer]);
        }
    }

    // GET /offer?id=...  -> single offer + reviews
    public function show()
    {
        $offer = Offer::find((int)($_GET['id'] ?? 0));
        if (!$offer) {
            set_flash('Offer not found.');
            redirect('');
        }
        $this->view('offers/show', [
            'offer'   => $offer,
            'summary' => Review::summaryForOffer($offer['id']),
            'reviews' => Review::listForOffer($offer['id']),
        ]);
    }

    // GET /offers/create
    public function createForm()
    {
        require_login();
        $this->view('offers/create', ['skills' => Skill::all()]);
    }

    private const LEVELS   = ['Beginner', 'Intermediate', 'Advanced'];
    private const STATUSES = ['active', 'inactive'];
    private const TITLE_MAX = 150;   // offers.title is VARCHAR(150)

    // Read and check the offer form. Returns [$fields, $errors]. Every value the
    // database would reject is caught here, so a bad post gets a message instead
    // of an uncaught mysqli exception.
    private function validated($withStatus)
    {
        $f = [
            'skill_id'    => (int)($_POST['skill_id'] ?? 0),
            'title'       => trim($_POST['title'] ?? ''),
            'description' => trim($_POST['description'] ?? ''),
            'level'       => $_POST['level'] ?? 'Beginner',
            'status'      => $_POST['status'] ?? 'active',
        ];
        $errors = [];
        if (!$f['skill_id'] || !Skill::find($f['skill_id'])) $errors[] = 'Choose a skill.';
        if ($f['title'] === '') {
            $errors[] = 'Title is required.';
        } elseif (mb_strlen($f['title']) > self::TITLE_MAX) {
            $errors[] = 'Title must be at most ' . self::TITLE_MAX . ' characters.';
        }
        if (!in_array($f['level'], self::LEVELS, true))   $errors[] = 'Choose a valid level.';
        if ($withStatus && !in_array($f['status'], self::STATUSES, true)) {
            $errors[] = 'Choose a valid status.';
        }
        return [$f, $errors];
    }

    // POST /offers/create
    public function store()
    {
        require_login();
        verify_csrf();
        $me = current_user();
        [$f, $errors] = $this->validated(false);

        if ($errors) {
            $this->view('offers/create', ['skills' => Skill::all(), 'errors' => $errors]);
            return;
        }
        Offer::create($me['id'], $f['skill_id'], $f['title'], $f['description'], $f['level']);
        set_flash('Offer created.');
        redirect('dashboard');
    }

    // GET /offers/edit?id=...
    public function editForm()
    {
        require_login();
        $me = current_user();
        $offer = Offer::findOwned((int)($_GET['id'] ?? 0), $me['id']);
        if (!$offer) {
            set_flash('Offer not found or not yours.');
            redirect('dashboard');
        }
        $this->view('offers/edit', ['offer' => $offer, 'skills' => Skill::all()]);
    }

    // POST /offers/edit?id=...
    public function update()
    {
        require_login();
        verify_csrf();
        $me = current_user();
        $id = (int)($_GET['id'] ?? 0);
        $offer = Offer::findOwned($id, $me['id']);
        if (!$offer) {
            set_flash('Offer not found or not yours.');
            redirect('dashboard');
        }
        [$f, $errors] = $this->validated(true);
        if ($errors) {
            // Re-show the form with what was typed, not the saved values.
            $this->view('offers/edit', ['offer' => array_merge($offer, $f),
                                        'skills' => Skill::all(), 'errors' => $errors]);
            return;
        }
        Offer::update($id, $me['id'], $f['skill_id'], $f['title'],
            $f['description'], $f['level'], $f['status']);
        set_flash('Offer updated.');
        redirect('dashboard');
    }

    // POST /offers/delete
    public function destroy()
    {
        require_login();
        verify_csrf();
        $me = current_user();
        Offer::delete((int)($_POST['id'] ?? 0), $me['id']);
        set_flash('Offer deleted.');
        redirect('dashboard');
    }
}
