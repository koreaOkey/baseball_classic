-- 20270101_002_create_user_settings.sql 되돌리기. 손으로만 돌린다.
-- 표를 지우지 않고 이름만 바꾼다. 앱은 다시 404 를 받고(적용 전과 같음) 폰에 저장된 값으로 동작한다.
-- 계정을 삭제하면 바뀐 이름의 표에서도 함께 지워진다.
-- 다시 켜려면 이름을 user_settings 로 되돌린다.

begin;

alter table public.user_settings rename to user_settings_disabled_20270101;

notify pgrst, 'reload schema';

commit;
