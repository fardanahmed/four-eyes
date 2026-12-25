// The slip begins with Amir's own signature, struck out. Every press of the button takes the next step.
const button = document.querySelector('.next');
const slip = document.querySelector('.slip');
const parts = [...slip.querySelectorAll('.line, .note')];
const [approver, approval, payer, payment] = parts;
const atFirst = parts.map((part) => part.innerHTML);
const labels = [button.textContent, 'Let Noor from accounts pay it', 'Start again'];
let step = 0;

function sign(line, name, note, word) {
  const time = new Date().toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  line.innerHTML = `<span>${name}</span>`;
  note.innerHTML = `<span class="yes">${word} <small>${time}</small></span>`;
}

button.onclick = () => {
  // It plays slowly by itself once. A press is answered at once.
  slip.classList.add('quick');
  step = (step + 1) % labels.length;
  if (step === 0) parts.forEach((part, i) => (part.innerHTML = atFirst[i]));
  if (step === 1) {
    sign(approver, 'Bilal Khan', approval, 'Approved.');
    payment.innerHTML = '<span>Waiting to be paid back.</span>';
  }
  if (step === 2) sign(payer, 'Noor Ahmed', payment, 'Paid back.');
  button.textContent = labels[step];
};
