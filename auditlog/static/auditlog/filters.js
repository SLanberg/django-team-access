document.addEventListener('DOMContentLoaded', () => {
    const preset = document.getElementById('activity-date');
    const custom = document.getElementById('activity-custom-dates');
    if (!preset || !custom) return;
    function updateDates() {
        const visible = preset.value === 'custom';
        custom.hidden = !visible;
        custom.querySelectorAll('input').forEach(input => { input.disabled = !visible; });
    }
    preset.addEventListener('change', updateDates);
    updateDates();
});
