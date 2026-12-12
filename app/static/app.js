// Le formulaire et l'API partagent la même origine : pas de serveur frontend séparé.
const form = document.querySelector('#trip-form');
const button = document.querySelector('#submit-button');
const panel = document.querySelector('.result');
const statusText = document.querySelector('#status');
const estimate = document.querySelector('#estimate');
const message = document.querySelector('#message');
const modelInfo = document.querySelector('#model-info');

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (!form.reportValidity()) return;
  button.disabled = true;
  panel.classList.remove('error');
  statusText.textContent = 'Calcul en cours…';
  estimate.textContent = '…';
  modelInfo.textContent = '';
  message.textContent = 'Le modèle traite votre demande.';
  const fields = new FormData(form);
  try {
    const response = await fetch('/predict', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        pickup_zone: Number(fields.get('pickup_zone')),
        dropoff_zone: Number(fields.get('dropoff_zone')),
        departure_datetime: fields.get('departure_datetime'),
      }),
      signal: AbortSignal.timeout(15000),
    });
    const data = await response.json();
    if (!response.ok) {
      const detail = typeof data.detail === 'string'
        ? data.detail
        : 'Vérifiez les zones et la date saisies.';
      throw new Error(detail);
    }
    statusText.textContent = 'Durée estimée du trajet';
    estimate.replaceChildren(document.createTextNode(data.duration_minutes.toLocaleString('fr-FR') + ' '));
    const unit = document.createElement('span');
    unit.textContent = 'min';
    estimate.append(unit);
    message.textContent = data.warnings.length
      ? data.warnings.join(' ')
      : 'Estimation historique, sans prise en compte du trafic en direct.';
    modelInfo.textContent = `Modèle : ${data.model_name} · Version du fichier : ${data.model_id}`;
  } catch (error) {
    panel.classList.add('error');
    statusText.textContent = 'Estimation indisponible';
    estimate.textContent = '—';
    message.textContent = error.name === 'TimeoutError'
      ? 'Le serveur met trop de temps à répondre. Réessayez.'
      : error.message;
  } finally {
    button.disabled = false;
  }
});
