<?php
// Parte di py-LAMP (GPL v3 o successiva). Con Mailpit acceso PHP esegue questo
// file prima di ogni pagina: WordPress manda la posta a Mailpit anche se un
// plugin ha impostato un altro server SMTP. I file del sito non cambiano.
if (!isset($GLOBALS['wp_filter'])) {
    $GLOBALS['wp_filter'] = array('phpmailer_init' => array(PHP_INT_MAX => array(
        'pylamp_mail' => array('accepted_args' => 1, 'function' => function ($m) {
            $m->isSMTP();
            $m->Host = '127.0.0.1';
            $m->Port = (int) ini_get('smtp_port');
            $m->SMTPAuth = false;
            $m->SMTPAutoTLS = false;
            $m->SMTPSecure = '';
        }))));
}
